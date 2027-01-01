"""Compatibility facade and execution gateway for StoryIDE Agent tools.

The server-owned definition catalogue lives in ``agent_tool_registry``. This
module retains existing handler imports and the single authorization/journal
gateway used by runtime callers.
"""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import inspect
import json
import logging
import os
import re
import signal
import shutil
import shlex
import sys
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pydantic import BaseModel, ValidationError

from .agent_chapter_drafts import (
    finalize_chapter_draft as _finalize_chapter_draft_store,
    get_ready_chapter_draft as _get_ready_chapter_draft,
    mark_chapter_draft_applied as _mark_chapter_draft_applied,
    mark_chapter_draft_stale as _mark_chapter_draft_stale,
    stage_chapter_draft_segment as _stage_chapter_draft_segment_store,
)

from .agent_author_constraints import snapshot_constraints
from .agent_authorization import decide_tool_authorization, live_authorization_mode, normalize_authorization_mode
from .agent_capability_status import DiscoveryResult, stable_capability_request_id, status_fields
from .agent_child_policy import CHILD_PROFILE_STAGED, child_staging_restriction, readonly_tool_subset
from .agent_links import blueprint_link
from .agent_plot_schema import is_plot_argument_error
from .agent_tool_search import search_deployable_tools
from .agent_tool_registry import (
    MAX_CONTEXT_TOOL_RESULT_CHARS,
    MAX_STORY_RULES_TOOL_RESULT_CHARS,
    build_story_tool_catalog,
)
from .agent_tool_plot import (
    get_plot_changes as _get_plot_changes,
    propose_plot_patch as _propose_plot_patch,
    read_plot_graph as _read_plot_graph,
    read_plot_node as _read_plot_node,
    request_plot_confirmation as _request_plot_confirmation,
    stage_plot_graph as _stage_plot_graph,
    validate_plot_graph as _validate_plot_graph,
)
from .agent_tool_blueprints import (
    read_blueprint as _read_blueprint,
    stage_blueprint_proposal as _stage_blueprint_proposal,
)
from .agent_runtime.neutral_result import neutral_outcome
from .agent_tool_contracts import (
    DOMAIN_RECEIPT_KEYS,
    EXTERNAL_PREFETCH_LIMIT,
    JOURNALED_REPORTS,
    AgentToolContext,
    ToolAccess,
    ToolDefinition,
    ToolHandler,
    ToolPreview,
    _agent_idempotency_key,
    child_receipt_id,
    effective_tool_effects,
    has_domain_receipt,
    validate_tool_arguments,
)
from .agent_tool_goals import (
    create_goal as _create_goal_tool,
    get_goal as _get_goal_tool,
    preview_create_goal as _preview_create_goal,
    preview_update_goal as _preview_update_goal,
    update_goal as _update_goal_tool,
)
from .agent_tool_context import (
    _arg_list_or_turn,
    _arg_or_turn,
    _context_bundle,
    _open_story_knowledge,
    _preview_story_context,
    _search_story,
    _search_story_context,
    get_current_context as _get_current_context_impl,
)
from .agent_tool_schemas import (
    StrictToolArgs,
    _validate_nested_payload,
    _NoArgs,
    CreativeWorkflowArgs,
    SuggestCreationStepArgs,
    GetStoryRulesArgs,
    ListDirectoryArgs,
    ReadFileArgs,
    SearchFilesArgs,
    WriteFileArgs,
    ApplyPatchArgs,
    RunBashArgs,
    ListSkillsArgs,
    ViewSkillArgs,
    ManageSkillArgs,
    GitStatusArgs,
    GitDiffArgs,
    SearchStoryArgs,
    ListChaptersArgs,
    ListEntitiesArgs,
    ListRelationshipsArgs,
    ListFactsArgs,
    ListThreadsArgs,
    ListProposalsArgs,
    RejectStoryProposalsArgs,
    ListCardSetsArgs,
    ListNarrativeRunsArgs,
    ListDraftCandidatesArgs,
    ListDeliveriesArgs,
    ReadChapterArgs,
    StageChapterDraftSegmentArgs,
    FinalizeChapterDraftArgs,
    WriteChapterArgs,
    StageStoryChangeArgs,
    AskUserQuestionArgs,
    AskStoryDirectionArgs,
    SearchStoryContextArgs,
    OpenStoryKnowledgeArgs,
    SearchAgentMemoryArgs,
    GetAgentMemoryArgs,
    ProposeAgentMemoryArgs,
    ForgetAgentMemoryArgs,
    PreviewStoryContextArgs,
    StoryIdArgs,
    ChapterSemanticArgs,
    StoryReferenceArgs,
    ListAuditsArgs,
    ListFindingsArgs,
    CommitListArgs,
    CommitDiffArgs,
    DeliveryPreviewArgs,
    DeliveryDetailArgs,
    CardSetDetailArgs,
    NarrativeRunDetailArgs,
    ListSettingCandidatesArgs,
    StageEntityChangeArgs,
    StageRelationshipChangeArgs,
    StageFactChangeArgs,
    StageMaterialChangeArgs,
    StageThreadChangeArgs,
    StageChapterChangeArgs,
    StageSemanticRefactorArgs,
    CreateCardSetArgs,
    UpdateStoryCardArgs,
    ReplaceStoryCardArgs,
    SelectStoryCardArgs,
    DiscardCardSetArgs,
    CreateNarrativeRunArgs,
    RunNarrativeArgs,
    CreateSettingRunArgs,
    StageDraftCandidateArgs,
    StageSettingCandidatesArgs,
    CreateAuditArgs,
    CreateDeliveryArgs,
    RequestToolCapabilitiesArgs,
    ExternalDiscoveryArgs,
    CalculateArgs,
    ReadDocumentArgs,
    WebSearchArgs,
    ReadMaterialStateAtPositionArgs,
    WriteStoryTimeModelArgs,
    CreateStoryPositionArgs,
    AddStoryPositionPrecedenceArgs,
)

from .agent_tool_commands import (
    WAIT_TIMEOUT_ERRORS,
    _GIT_DIFF_HEADER,
    _SAFE_COMMAND_OPTIONS,
    _SAFE_COMMANDS,
    _SAFE_GIT_GLOBAL_OPTIONS,
    _SAFE_GIT_SUBCOMMAND_OPTIONS,
    _SAFE_GIT_SUBCOMMANDS,
    _chapter_id_for_git_path,
    _decode_process_output,
    _execute_process,
    _filter_git_diff_by_scope,
    _filter_git_status_by_scope,
    _get_agent_runtime,
    _git_diff,
    _git_header_paths,
    _git_status,
    _git_status_paths,
    _git_unavailable,
    _preview_run_bash,
    _read_limited_output,
    _reject_high_risk_command,
    _resolve_safe_executable,
    _run_bash,
    _safe_process_environment,
    _validate_git_argv,
    _validate_workspace_argument,
)

from .agent_tool_workspace import workspace_path as _workspace_path
from .agent_tool_workspace import workspace_path_text as _workspace_path_text
from .agent_tool_workspace import workspace_root as _workspace_root
from .agent_tool_scope import (
    _HISTORY_RECORD_TYPES,
    _chapter_verdict,
    _project_direct_cognitive_record,
    _record_scope_details,
    _record_verdict,
    _scrub,
    _withheld_record,
    _canonical_record_text,
    _embedded_json,
    _history_payloads_of,
    _history_text_of,
    _judgeable,
    _message_records,
    _project_history_message,
    _project_history_tree,
    _records_inside,
    _reference,
    _scope_window,
    _sliced,
    resolve_turn_scope,
    scope_history_for_turn,
    tool_scope as _tool_scope,
)
from .agent_tool_scope_filters import (
    _DIFF_ANNOTATION_COLLECTIONS,
    _DIFF_RECORD_TYPES,
    _DIRECT_SCOPE_LOOKUP_NOT_FOUND,
    _DIRECT_SCOPE_LOOKUP_UNAVAILABLE,
    _NOTE_PATH_LIST_KEYS,
    _SCOPE_ROW_IDENTITY_KEYS,
    _audit_chapter_map,
    _bare_record_types,
    _drop_blocked_rows,
    _exclude_unjudged_notes,
    _filter_embedded_json,
    _filter_note_path_list,
    _filter_record_id_refs,
    _looks_like_record_id,
    _record_id_types,
    _row_is_blocked,
    _scope_filter_diff,
    _scope_filter_list,
    _scope_filter_tree,
    _scope_partition,
    _strip_source_identities,
    _trim_scope_manifest_rows,
    _withheld_aggregate,
    scope_lookup_unavailable_for_model,
    withheld_for_model,
)

from .agent_tool_files import (
    apply_patch as _apply_patch_impl,
    bounded_text as _bounded_text,
    chapter_for_note as _chapter_for_note,
    hidden_project_text_paths as _hidden_project_text_paths,
    hidden_skill_roots as _hidden_skill_roots,
    is_inside_hidden_path as _inside_hidden_path,
    list_directory as _list_directory_impl,
    note_chapter_index as _note_chapter_index,
    preview_apply_patch as _preview_apply_patch_impl,
    preview_write_file as _preview_write_file_impl,
    project_skill_material_hidden as _project_skill_material_hidden,
    reject_direct_chapter_write as _reject_direct_chapter_write,
    read_file as _read_file_impl,
    read_document as _read_document_impl,
    read_utf8_file as _read_utf8_file,
    search_files as _search_files_impl,
    unique_withheld as _unique_withheld,
    write_file as _write_file_impl,
)
from .agent_tool_proposals import (
    _apply_story_proposals,
    _reject_story_proposals,
    _chapter_change_values,
    _fact_values,
    _relationship_values,
    _source_revision,
    _stage_chapter_change,
    _stage_entity_change,
    _stage_fact_change,
    _stage_material_change,
    _read_story_time_model,
    _read_material_state_at_position,
    _write_story_time_model,
    _create_story_position,
    _add_story_position_precedence,
    _stage_relationship_change,
    _stage_semantic_refactor,
    _stage_story_change,
    _stage_thread_change,
    _stage_typed_proposal,
    _thread_change_values,
    _preview_apply_story_proposals,
    _preview_reject_story_proposals,
)
from .agent_tool_story_engine import (
    analyze_story_change as _analyze_story_change,
    query_story_state as _query_story_state,
    stage_story_changeset as _stage_story_changeset,
    trace_story_evidence as _trace_story_evidence,
    validate_story_changeset as _validate_story_changeset,
)
from .story_material_candidates import bounded_changes as bounded_material_changes
from .story_write_coordinator import preview_record_change
from .agent_tool_skills import (
    _attached_skill_archive,
    inspect_attached_skill_archive as _inspect_attached_skill_archive,
    skill_store_inspect as _skill_store_inspect,
    skill_store_search as _skill_store_search,
    install_attached_skill_archive as _install_attached_skill_archive,
    list_skills as _list_skills,
    manage_skill as _manage_skill,
    preview_install_attached_skill_archive as _preview_install_attached_skill_archive,
    preview_manage_skill as _preview_manage_skill,
    skill_runtime as _skill_runtime,
    view_skill as _view_skill,
)
from .agent_tool_web_search import web_search as _web_search
from .agent_tool_web_fetch import web_fetch as _web_fetch
from .agent_tool_calculator import calculate as _calculate
from .agent_tool_story_reads import (
    _analyze_chapter_semantics,
    _diff_story_commit,
    _find_story_semantic_references,
    _get_story_card_set,
    _get_story_delivery,
    _get_entity_resources,
    _get_story_entity,
    _get_material_detail,
    _get_material_schema,
    _get_story_fact,
    _get_story_graph,
    _get_story_narrative_run,
    _get_story_project,
    _get_story_relationship,
    _get_story_rules as _get_story_rules_impl,
    _get_story_thread,
    _list_pending_proposals,
    _list_story_audits,
    _list_story_card_sets,
    _list_story_chapters,
    _list_story_commits,
    _list_story_deliveries,
    _list_story_diagnostics,
    _list_story_draft_candidates,
    _list_story_entities,
    _list_story_facts,
    _list_story_findings as _list_story_findings_impl,
    _list_story_narrative_runs,
    _list_story_relation_types,
    _list_story_relationships,
    _list_story_setting_candidates,
    _list_story_threads,
    _narrative_store,
    _preview_story_delivery,
    _read_chapter,
)
from .agent_tool_relation_types import (
    create_story_relation_type as _create_story_relation_type,
    preview_create_story_relation_type as _preview_create_story_relation_type,
)
from .agent_tool_material_fields import (
    create_material_extension_field as _create_material_extension_field,
    get_material_extension_properties as _get_material_extension_properties,
    preview_create_material_extension_field as _preview_create_material_extension_field,
    preview_material_extension_values as _preview_material_extension_values,
)
from .agent_tool_memory import (
    _forget_agent_memory,
    _get_agent_memory,
    _memory_gate,
    _preview_forget_agent_memory,
    _preview_propose_agent_memory,
    _propose_agent_memory,
    _search_agent_memory,
)
from .agent_tool_history import (
    open_agent_history as _open_agent_history,
    search_agent_history as _search_agent_history,
)
from .agent_tool_continuity import (
    _propose_canon_from_settlement,
    _read_chapter_settlement,
    _run_blind_reader_review,
    _run_chapter_settlement,
    _run_chapter_seam_review,
)
from .agent_tool_style import (
    _analyze_style_sample,
    _check_prose_style,
    _compile_scene_style,
    _stage_style_profile,
)
from .agent_tool_narrative_workflows import (
    SCOPE_AUDIT_KEY,
    _ask_story_direction,
    _create_story_audit,
    _create_story_card_set,
    _create_story_delivery,
    _create_story_narrative_run,
    _create_story_setting_run,
    _discard_story_card_set,
    _draw_cards,
    _narrative_draft_text,
    _preview_run_story_narrative,
    _replace_story_card,
    _run_story_narrative as _run_story_narrative_impl,
    _select_story_card,
    _stage_story_draft_candidate,
    _stage_story_setting_candidates,
    _update_story_card,
    narrative_execution_status,
    narrative_journal_result,
)

from .agent_memory import (
    AgentMemoryConflict,
    AgentMemoryStore,
    memory_reference_records,
)
from .agent_tool_outcomes import (
    ToolArgsInvalid,
    ToolCancelled,
    ToolDeferred,
    ToolOutcome,
    ToolRejected,
)
from .context_builder import build_context
from .agent_limits import bounded_value, payload_too_large, serialized_size
from .agent_skills import SkillError, SkillRuntime, project_skill_roots
from .agent_store import AgentConflict
from .story_narrative import NarrativeError, NarrativeStore
from .story_rag import retrieve_story_context
from .scope_projection import (
    HIDDEN_BUDGET_SCALAR_KEYS,
    SCOPE_ROW_IDENTITY_KEYS,
    project_cognitive_record,
    trim_scope_rows,
)
from .story_knowledge import read_story_rule_documents
from .story_review import ReviewError, ReviewService
from .story_semantics import SemanticError, analyze_story_document, find_story_references, preview_refactor
from .story_documents import ChapterDocumentAdapter, content_fingerprint
from .story_job_worker import StoryJobWorker
from .story_state import (
    CHAPTER_STATUSES,
    COGNITION_BEARING_RECORD_TYPES,
    ENTITY_KINDS,
    FACT_STATUSES,
    RELATION_CONFIDENCES,
    RELATION_SOURCES,
    RELATION_STATUSES,
    RELATION_VISIBILITIES,
    RELATION_TYPE_ALIASES_BY_ID,
    THREAD_STATUSES,
    StoryStateError,
    StoryStateStore,
)
from .utils import get_note_content
MAX_TOOL_ARGS_CHARS = 240_000
logger = logging.getLogger(__name__)


async def _get_current_context(ctx: AgentToolContext, args: _NoArgs) -> dict[str, Any]:
    """Bind the extracted handler to the legacy injectable context builder."""

    result = await _get_current_context_impl(ctx, args, build_context_fn=build_context)
    from .story_creation_guidance import can_suggest, current_creation_facts
    if can_suggest(ctx.context_snapshot):
        from .agent_tool_context import run_in_story_executor
        result["creation"] = await run_in_story_executor(ctx.store, current_creation_facts, ctx)
    return result


async def _creative_workflow(ctx: AgentToolContext, args: CreativeWorkflowArgs) -> dict[str, Any]:
    from .agent_tool_context import run_in_story_executor
    if ctx.context_snapshot.get("_plot_phase"):
        from .agent_plot_flow import prepare_plot_workflow
        return await run_in_story_executor(ctx.store, prepare_plot_workflow, ctx, args.action, args.workflow)
    from .story_creation_guidance import creative_workflow
    return await run_in_story_executor(ctx.store, creative_workflow, ctx, args.action, args.workflow)


async def _suggest_creation_step(ctx: AgentToolContext, args: SuggestCreationStepArgs) -> dict[str, Any]:
    from .agent_tool_context import run_in_story_executor
    from .story_creation_guidance import suggest_creation_step
    return await run_in_story_executor(ctx.store, suggest_creation_step, ctx, args.step, args.reason)


async def _get_story_rules(ctx: AgentToolContext, args: GetStoryRulesArgs | None = None) -> dict[str, Any]:
    """Preserve the facade's injectable rule reader while delegating policy."""

    return await _get_story_rules_impl(
        ctx,
        args,
        read_story_rule_documents_fn=read_story_rule_documents,
    )


async def _list_story_findings(ctx: AgentToolContext, args: ListFindingsArgs) -> dict[str, Any]:
    """Preserve the facade's injectable audit-to-chapter lookup for existing callers."""

    return await _list_story_findings_impl(
        ctx,
        args,
        audit_chapter_map_fn=_audit_chapter_map,
    )


async def _run_story_narrative(ctx: AgentToolContext, args: RunNarrativeArgs) -> dict[str, Any]:
    """Keep the legacy injectable worker seam while delegating workflow logic."""

    return await _run_story_narrative_impl(ctx, args, worker_factory=StoryJobWorker)


class AgentLoopCircuitOpen(RuntimeError):
    """A deterministic loop-safety signal that must stop the model run."""

    code = "agent_loop_circuit_open"

    def __init__(self, reason: str, message: str) -> None:
        self.reason = str(reason or "loop_safety")
        self.message = str(message or "Agent loop stopped by the safety circuit")
        super().__init__(self.message)


class AgentOutcomeUnknown(RuntimeError):
    """A dispatched tool call whose effect may have happened, with no terminal evidence.

    Not a failure to retry and not a rollback claim: the run stops, the operation stays
    ``outcome_unknown`` until business evidence (YMC05) settles it, and no later tool or
    model turn runs on top of it.
    """

    code = "outcome_unknown"

    def __init__(self, operation_id: str, detail: str = "") -> None:
        self.operation_id = str(operation_id or "")
        self.message = str(detail or "the tool call may have reached the outside world")
        super().__init__(self.message)


class AgentPlanBudgetExceeded(RuntimeError):
    """The current execution plan has used its server-owned mutation budget."""

    code = "agent_plan_budget_exhausted"

    def __init__(self, limit: int, completed: int) -> None:
        self.limit = max(0, int(limit))
        self.completed = max(0, int(completed))
        self.message = (
            f"Agent 本轮已使用 {self.completed} 次写入尝试，达到计划变更预算（{self.limit}），"
            "已停止继续写入。尝试次数不等于成功提交数；已成功提交的变更保留，"
            "剩余任务尚未完成。请基于当前进度发送更小的后续任务。"
        )
        super().__init__(self.message)


class AgentPlanPhaseViolation(RuntimeError):
    """A model attempted to mutate before the mandatory inspection phase."""

    code = "agent_plan_phase_violation"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or "Agent 在读取当前上下文前尝试写入，已阻止本次变更。"
        super().__init__(self.message)


class NarrativeExecutionStopped(AgentPlanPhaseViolation):
    """A known terminal worker failure cannot satisfy the execution step."""

    code = "narrative_execution_failed"


def _empty_tool_result(value: Any) -> bool:
    """Recognize empty retrieval-like results without treating status objects as empty."""

    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (bytes, bytearray, list, tuple, set, frozenset)):
        return not value
    if isinstance(value, Mapping):
        if not value:
            return True
        for key in ("results", "items", "entities", "matches", "data"):
            if key in value and not value[key]:
                return True
    return False


_TOOL_NOT_FOUND_RE = re.compile(
    r"(?:tool\s+.+?\s+not\s+found|tool_not_found|未知工具)",
    re.IGNORECASE,
)
_WRITE_TOOL_PREFIXES = (
    "write_",
    "edit_",
    "update_",
    "delete_",
    "create_",
    "stage_",
    "commit_",
    "apply_",
    "manage_",
    "remove_",
    "set_",
    "put_",
    "patch_",
    "post_",
    "move_",
    "rename_",
    "save_",
    "record_",
    "append_",
    "insert_",
)


def _extract_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, Sequence) and not isinstance(content, (bytes, bytearray)):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping):
                if block.get("text") is not None:
                    parts.append(str(block.get("text") or ""))
            elif getattr(block, "text", None) is not None:
                parts.append(str(getattr(block, "text") or ""))
        return "\n".join(parts)
    return "" if content is None else str(content)


def _looks_like_write_tool(tool_name: str, details: Mapping[str, Any]) -> bool:
    access = str(details.get("access") or "").strip().lower()
    if access in {"write", "mutate", "propose", "author_action"}:
        return True
    if access == "read":
        return False
    lowered = str(tool_name or "").strip().lower()
    return lowered.startswith(_WRITE_TOOL_PREFIXES)


_TRANSIENT_RETRYABLE_ERROR_CODES = frozenset(
    {
        "provider_failed",
        "provider_timeout",
        "rate_limited",
        "service_unavailable",
        "upstream_unavailable",
    }
)


def _is_transient_retryable_tool_result(result: Any) -> bool:
    if not isinstance(result, Mapping):
        return False
    if result.get("retryable") is True:
        return True
    code = str(result.get("error_code") or result.get("code") or "").strip().casefold()
    return code in _TRANSIENT_RETRYABLE_ERROR_CODES


_EffectKey = tuple[str, str, str]  # registered tool, provider call, full argument fingerprint


@dataclass
class ToolLoopGuard:
    """Small deterministic guard for repeated or fruitless tool calls.

    It is intentionally independent of model self-assessment: the hard
    circuit only consumes observable tool-call signatures and return values.
    """

    max_identical_consecutive: int = 2
    max_empty_consecutive: int = 3
    max_identical_state_consecutive: int = 2
    max_mutations: int | None = None
    require_inspection: bool = False
    max_batch_error_consecutive: int = 5
    max_failed_turns_consecutive: int = 3
    max_same_tool_error_consecutive: int = 4
    max_identical_error_consecutive: int = 2
    max_tool_not_found_consecutive: int = 3
    readonly_window_size: int = 16
    max_readonly_window_repeats: int = 3
    _last_signature: str = field(default="", init=False, repr=False)
    _identical_consecutive: int = field(default=0, init=False, repr=False)
    _empty_consecutive: int = field(default=0, init=False, repr=False)
    _identical_state_consecutive: int = field(default=0, init=False, repr=False)
    _last_state_fingerprint: str = field(default="", init=False, repr=False)
    _state_history: list[str] = field(default_factory=list, init=False, repr=False)
    _error_consecutive: int = field(default=0, init=False, repr=False)
    _batch_error_consecutive: int = field(default=0, init=False, repr=False)
    _failed_turns_consecutive: int = field(default=0, init=False, repr=False)
    _plot_shape_failures: int = field(default=0, init=False, repr=False)
    _plot_correction_used: bool = field(default=False, init=False, repr=False)
    _last_error_tool_name: str = field(default="", init=False, repr=False)
    _same_tool_error_consecutive: int = field(default=0, init=False, repr=False)
    _last_error_signature: str = field(default="", init=False, repr=False)
    _identical_error_consecutive: int = field(default=0, init=False, repr=False)
    _tool_not_found_consecutive: int = field(default=0, init=False, repr=False)
    _readonly_call_window: list[str] = field(default_factory=list, init=False, repr=False)
    _mutation_count: int = field(default=0, init=False, repr=False)
    _inspection_complete: bool = field(default=False, init=False, repr=False)
    _verification_complete: bool = field(default=False, init=False, repr=False)
    _inspected_chapters: set[str] = field(default_factory=set, init=False, repr=False)
    _pending_effects: set[_EffectKey] = field(default_factory=set, init=False, repr=False)
    _partial_effects: set[_EffectKey] = field(default_factory=set, init=False, repr=False)
    unresolved_operation: str = field(default="", init=False, repr=False)
    verify_by_call: bool = field(default=False, init=False)
    _transient_retry_signature: str = field(default="", init=False, repr=False)

    def configure_plan(
        self,
        *,
        max_mutations: int | None,
        require_inspection: bool,
        initial_mutations: int = 0,
    ) -> None:
        """Apply a server-created plan envelope to this run's guard."""

        self.max_mutations = (
            max(0, int(max_mutations)) if max_mutations is not None else None
        )
        self.require_inspection = bool(require_inspection)
        self._mutation_count = max(0, int(initial_mutations))
        self._inspection_complete = not self.require_inspection
        self._verification_complete = False
        self._inspected_chapters.clear()
        self._pending_effects.clear()
        self._partial_effects.clear()
        self.unresolved_operation = ""
        self.verify_by_call = False

    @property
    def mutation_count(self) -> int:
        return self._mutation_count

    @property
    def inspection_complete(self) -> bool:
        return self._inspection_complete

    @property
    def verification_complete(self) -> bool:
        return self._verification_complete and not (self._pending_effects or self._partial_effects)

    @property
    def missing_effect_receipt(self) -> bool:
        return bool(self._pending_effects)

    @property
    def partial_effect_count(self) -> int:
        return len(self._partial_effects)

    @property
    def narrative_failed(self) -> bool:
        return any(name == "run_story_narrative" for name, _, _ in self._partial_effects)

    def inspected_chapter(self, chapter_id: str) -> bool:
        return bool(chapter_id and chapter_id in self._inspected_chapters)

    def record_progress(self, operation: Mapping[str, Any]) -> None:
        """Restore partial batches and worker failures, including earlier receipts."""
        result = operation.get("result")
        if operation.get("tool_name") == "run_story_narrative" and operation.get("status") == "applied":
            preview = operation.get("preview") or {}
            status = narrative_execution_status(
                result, project_id=operation["project_id"], run_id=preview.get("target"),
                job_id=preview.get("job_id"),
            )
            if status != "succeeded":
                # Prior applied rows are immutable. Neither verify nor re-execute
                # one whose worker evidence contradicts that terminal label.
                self.unresolved_operation = operation["operation_id"]
                self._pending_effects.add((
                    operation["tool_name"], str(operation["tool_call_id"]), str(operation["args_hash"]),
                ))
            return
        if (
            operation.get("tool_name") == "run_story_narrative"
            and operation.get("status") == "failed"
            and isinstance(result, Mapping)
        ) or (
            operation.get("status") == "applied"
            and operation.get("tool_name") in {"apply_story_proposals", "reject_story_proposals"}
            and isinstance(result, Mapping)
            and (result.get("complete") is False or result.get("failed_count") or result.get("not_attempted_proposal_ids"))
        ):
            self._partial_effects.add((
                operation["tool_name"], str(operation["tool_call_id"]), str(operation["args_hash"]),
            ))

    def verify_replay(self, operation: Mapping[str, Any]) -> None:
        self.record_progress(operation)
        if self.unresolved_operation:
            raise AgentOutcomeUnknown(self.unresolved_operation, "叙事任务历史回执与执行状态不符。")
        self.mark_server_verification()

    def observe_effect(
        self, key: _EffectKey, *, result: Any,
        operation: Mapping[str, Any] | None = None,
        raw_args: Mapping[str, Any] | None = None,
    ) -> bool:
        """Settle only this call. An unsuccessful attempt is not a missing write receipt."""
        if key not in self._pending_effects:
            return False
        if operation is not None:
            if not (
                operation.get("status") == "applied" and operation.get("operation_id")
                and operation.get("tool_name") == key[0]
                and operation.get("tool_call_id") == key[1]
                and operation.get("args_hash") == key[2]
            ):
                return False
            self.record_progress({**operation, "result": result})
        elif not (
            isinstance(result, Mapping) and raw_args is not None and _tool_args_hash(raw_args) == key[2]
            and has_domain_receipt(key[0], raw_args, result)
        ):
            return False
        self._pending_effects.discard(key)
        self.mark_server_verification()
        return True

    def failed_attempt(self, key: _EffectKey | None) -> None:
        if key is not None:
            self._pending_effects.discard(key)

    def mark_server_inspection(self) -> None:
        """Record a bounded server-side read performed before a safe write."""

        self._inspection_complete = True

    def mark_server_verification(self) -> None:
        """Record a durable server-owned postflight verification.

        A successful operation journal transition is stronger evidence than a
        model repeating a read after the write.  Keep this explicit so an
        unrelated read cannot accidentally satisfy the completion gate.
        """

        self._inspection_complete = True
        self._verification_complete = True

    def reset_read_state_sequence(self) -> None:
        """Clear prior read-only state convergence tracking after a stale-revision refusal.

        A ``blueprint_stale`` rejection asks the model to re-read the blueprint so it
        can pick up the current revision pointers. Keeping the previous read fingerprint
        would falsely trip ``no_progress_state`` on that legitimate refresh read while
        leaving exact duplicate and consecutive-error guards intact.
        """

        self._last_state_fingerprint = ""
        self._identical_state_consecutive = 0
        self._state_history.clear()
        self._readonly_call_window.clear()

    def before_call(
        self, tool_name: str, raw_args: Any, *, mutating: bool = False, effect_call_id: str | None = None,
    ) -> _EffectKey | None:
        args_hash = _tool_args_hash(raw_args)
        signature = f"{str(tool_name).strip()}:{args_hash}"
        if signature == self._last_signature:
            self._identical_consecutive += 1
        else:
            self._last_signature = signature
            self._identical_consecutive = 1
            self._transient_retry_signature = ""
        if self._identical_consecutive >= max(2, int(self.max_identical_consecutive)):
            raise AgentLoopCircuitOpen(
                "duplicate_tool_call",
                f"Agent 已连续重复调用相同工具和参数（{tool_name}），为避免原地循环已停止。",
            )
        if mutating:
            # Versioned calls use the gateway's own per-target preview or the
            # domain adapter's CAS. Only legacy plans take a turn-wide read.
            if effect_call_id is None and self.require_inspection and not self._inspection_complete:
                raise AgentPlanPhaseViolation()
            if self.max_mutations is not None and self._mutation_count >= self.max_mutations:
                raise AgentPlanBudgetExceeded(self.max_mutations, self._mutation_count)
            self._mutation_count += 1
            self._verification_complete = False
            if effect_call_id is not None:
                self.verify_by_call = True
                key = (tool_name, effect_call_id, args_hash)
                self._pending_effects.add(key)
                return key
        return None

    def observe_result(
        self,
        result: Any,
        *,
        tool_name: str = "",
        read_only: bool = False,
        raw_args: Mapping[str, Any] | None = None,
    ) -> None:
        if read_only:
            self._inspection_complete = True
            if isinstance(result, Mapping) and not result.get("withheld") and not result.get("error"):
                chapter = result.get("chapter")
                if tool_name == "read_chapter" and isinstance(chapter, Mapping) and "content" in result:
                    self._inspected_chapters.add(str(chapter.get("id") or ""))
                elif tool_name == "get_current_context" and result.get("fingerprint") and result.get("model_input"):
                    self._inspected_chapters.add(str(result.get("chapter_id") or ""))
        elif (
            tool_name == "write_chapter"
            and isinstance(result, Mapping)
            and str(result.get("status") or "").casefold() == "committed"
            and str(result.get("after_hash") or "").strip()
            and isinstance(result.get("chapter"), Mapping)
        ):
            # write_chapter reads the live revision before updating and returns
            # the new revision plus after_hash. That durable result is a
            # server-owned verification for this canonical operation; requiring
            # the model to issue a redundant second read only creates a false
            # failure after an otherwise successful author-approved write.
            self._verification_complete = True
        if _empty_tool_result(result):
            self._empty_consecutive += 1
        else:
            self._empty_consecutive = 0
        if self._empty_consecutive >= max(3, int(self.max_empty_consecutive)):
            raise AgentLoopCircuitOpen(
                "empty_tool_result",
                "Agent 已连续收到空结果，为避免无效循环已停止。",
            )
        error_result = isinstance(result, Mapping) and (
            result.get("error")
            or str(result.get("status") or result.get("outcome") or "").casefold()
            in {"error", "failed", "failure"}
        )
        outcome = ""
        if isinstance(result, Mapping):
            outcome = str(result.get("status") or result.get("outcome") or "").casefold()
        outcome_unknown = outcome in {"unknown", "outcome_unknown"}
        # A successful mutation can legitimately return the same compact
        # status (for example ``{"applied": true}``) while changing a
        # different record. State-fingerprint convergence is therefore only
        # meaningful for read-only inspection results; exact duplicate calls
        # remain guarded above for all tools. A successful non-read-only step
        # also breaks the read-state sequence: staging a blueprint proposal,
        # for example, intentionally leaves the adopted blueprint unchanged,
        # so comparing reads from before and after that write is a false loop.
        if not _empty_tool_result(result) and not error_result and not outcome_unknown:
            if not read_only:
                self._last_state_fingerprint = ""
                self._identical_state_consecutive = 0
                self._state_history.clear()
            else:
                # Equal payloads from different entities, searches or read
                # windows are separate observations. In a parallel batch the
                # latest before_call belongs to another call, so the gateway
                # must supply this result's own arguments explicitly. The
                # fallback retains the sequential guard-only calling style.
                signature = (
                    f"{str(tool_name).strip()}:{_tool_args_hash(raw_args)}"
                    if raw_args is not None else self._last_signature
                )
                state_fingerprint = _tool_args_hash((signature, result))
                if state_fingerprint == self._last_state_fingerprint:
                    self._identical_state_consecutive += 1
                else:
                    self._last_state_fingerprint = state_fingerprint
                    self._identical_state_consecutive = 1
                self._state_history.append(state_fingerprint)
                self._state_history = self._state_history[-6:]
                if self._identical_state_consecutive >= max(2, int(self.max_identical_state_consecutive)):
                    raise AgentLoopCircuitOpen(
                        "no_progress_state",
                        "Agent 连续获得相同的非空状态，未产生可观测进展，已停止。",
                    )
                if (
                    len(self._state_history) >= 4
                    and self._state_history[-1] == self._state_history[-3]
                    and self._state_history[-2] == self._state_history[-4]
                    and self._state_history[-1] != self._state_history[-2]
                ):
                    raise AgentLoopCircuitOpen(
                        "state_oscillation",
                        "Agent 的工具状态在两个结果之间振荡，未产生可观测进展，已停止。",
                    )
        if error_result:
            self._error_consecutive += 1
            effective_sig = (
                f"{str(tool_name).strip()}:{_tool_args_hash(raw_args)}"
                if raw_args is not None and str(tool_name).strip()
                else self._last_signature
            )
            if (
                effective_sig
                and _is_transient_retryable_tool_result(result)
                and self._transient_retry_signature != effective_sig
            ):
                # Allow one immediate retry after a transient upstream error
                # (e.g. HTTP 503/timeout); a third identical attempt still trips.
                self._transient_retry_signature = effective_sig
                self._identical_consecutive = 0
        else:
            self._error_consecutive = 0
            self._transient_retry_signature = ""
        if self._error_consecutive >= 3:
            raise AgentLoopCircuitOpen(
                "repeated_tool_error",
                f"Agent 连续收到 {self._error_consecutive} 次工具错误，已停止以避免发散。",
            )

    def observe_batch(
        self,
        assistant_message: Any,
        tool_results: Sequence[Any],
        *,
        tool_access_resolver: Callable[[str], str] | None = None,
    ) -> None:
        """Observe one completed tool batch across all error paths and non-adjacent loops.

        Covers:
        - R1: cross-turn consecutive tool failures (default 5, excluding budget_refused).
        - R2: consecutive all-failed turns (default 3, 0 successes and >=1 non-budget error).
        - R3: same tool consecutive failures even with tweaked arguments (default 4).
        - R4: consecutive identical error (default 2) or tool-not-found streak (default 3).
        - R5: sliding window non-adjacent readonly repeats (default >=3 in last 16), reset by writes.
        """
        calls_by_id: dict[str, tuple[str, Any]] = {}
        msg_content = (
            assistant_message.get("content")
            if isinstance(assistant_message, Mapping)
            else getattr(assistant_message, "content", None)
        )
        if isinstance(msg_content, Sequence) and not isinstance(msg_content, (str, bytes, bytearray)):
            for block in msg_content:
                if isinstance(block, Mapping):
                    btype = str(block.get("type") or "")
                    cid = str(block.get("id") or "")
                    cname = str(block.get("name") or "")
                    cargs = block.get("arguments")
                    if cid and (btype in {"toolCall", "tool_call"} or (cname and cargs is not None)):
                        calls_by_id[cid] = (cname, cargs if cargs is not None else {})
                else:
                    cid = str(getattr(block, "id", "") or "")
                    cname = str(getattr(block, "name", "") or "")
                    if cid and cname and hasattr(block, "arguments"):
                        cargs = getattr(block, "arguments", None)
                        calls_by_id[cid] = (cname, cargs if cargs is not None else {})

        turn_successes = 0
        turn_errors = 0
        plot_shape_error = False
        had_prior_batch_error = self._batch_error_consecutive > 0
        had_prior_same_tool = self._same_tool_error_consecutive > 0
        batch_not_found_tools: set[str] = set()

        for result in tool_results:
            if isinstance(result, Mapping):
                details = result.get("details")
                call_id = str(result.get("tool_call_id") or result.get("toolCallId") or "")
                tool_name = str(result.get("tool_name") or result.get("toolName") or "")
                is_error = bool(result.get("is_error") or result.get("isError"))
                content = result.get("content")
            else:
                details = getattr(result, "details", None)
                call_id = str(getattr(result, "tool_call_id", "") or "")
                tool_name = str(getattr(result, "tool_name", "") or "")
                is_error = bool(getattr(result, "is_error", False))
                content = getattr(result, "content", None)

            details_map = details if isinstance(details, Mapping) else {}
            # Skip normal control-flow signals (deferral / explicit stop / unknown outcome)
            if (
                details_map.get("storyide_suspend") is not None
                or details_map.get("storyide_stop_run") is not None
                or details_map.get("storyide_outcome_unknown") is not None
            ):
                continue

            call_name, call_args = calls_by_id.get(call_id, (tool_name, {}))
            effective_name = str(tool_name or call_name or "").strip()

            # Skip successful capability expansion requests
            if effective_name == "request_tool_capabilities" and not is_error:
                continue

            text = _extract_result_text(content)
            invalid_plot = is_error and is_plot_argument_error(effective_name, text)
            # Exclude budget_refused: controlled finalization handles exhausted dispatches
            if is_error and (
                (not invalid_plot and "budget_refused" in text.lower())
                or str(details_map.get("code") or "") == "budget_refused"
            ):
                continue

            signature = f"{effective_name}:{_tool_args_hash(call_args)}"
            if is_error:
                turn_errors += 1
                plot_shape_error = len(tool_results) == 1 and invalid_plot
                is_not_found = not invalid_plot and bool(_TOOL_NOT_FOUND_RE.search(text))
                # Parallel calls to the same unactivated/missing tool inside a single
                # model response were emitted before the model saw any error feedback
                # (e.g. "call request_tool_capabilities(...) first"). Count them once
                # per batch so the model gets a chance to self-correct on the next turn.
                if is_not_found and effective_name and effective_name in batch_not_found_tools:
                    continue
                if is_not_found and effective_name:
                    batch_not_found_tools.add(effective_name)

                batch_limit = max(2, int(self.max_batch_error_consecutive))
                same_tool_limit = max(2, int(self.max_same_tool_error_consecutive))
                not_found_limit = max(2, int(self.max_tool_not_found_consecutive))
                identical_limit = max(2, int(self.max_identical_error_consecutive))

                if had_prior_batch_error or self._batch_error_consecutive < batch_limit - 1:
                    self._batch_error_consecutive += 1

                if is_not_found:
                    self._tool_not_found_consecutive += 1
                else:
                    self._tool_not_found_consecutive = 0

                if signature == self._last_error_signature:
                    self._identical_error_consecutive += 1
                else:
                    self._last_error_signature = signature
                    self._identical_error_consecutive = 1

                if effective_name and effective_name == self._last_error_tool_name:
                    if had_prior_same_tool or self._same_tool_error_consecutive < same_tool_limit - 1:
                        self._same_tool_error_consecutive += 1
                else:
                    self._last_error_tool_name = effective_name
                    self._same_tool_error_consecutive = 1
                    had_prior_same_tool = False

                if self._identical_error_consecutive >= identical_limit:
                    raise AgentLoopCircuitOpen(
                        "duplicate_tool_call",
                        f"Agent 连续 {self._identical_error_consecutive} 次触发相同的工具错误（{effective_name}），已停止以避免死循环。",
                    )
                if self._tool_not_found_consecutive >= not_found_limit:
                    raise AgentLoopCircuitOpen(
                        "repeated_tool_error",
                        f"Agent 连续 {self._tool_not_found_consecutive} 次调用不存在的工具（{effective_name}），已停止以避免无效循环。",
                    )
                if self._same_tool_error_consecutive >= same_tool_limit:
                    raise AgentLoopCircuitOpen(
                        "repeated_tool_error",
                        f"Agent 对工具 {effective_name} 连续失败 {self._same_tool_error_consecutive} 次（即使参数微调），已停止以避免硬试循环。",
                    )
                if self._batch_error_consecutive >= batch_limit:
                    raise AgentLoopCircuitOpen(
                        "repeated_tool_error",
                        f"Agent 跨轮连续 {self._batch_error_consecutive} 次工具调用失败，已停止以避免死循环。",
                    )
            else:
                turn_successes += 1
                self._batch_error_consecutive = 0
                had_prior_batch_error = False
                self._last_error_tool_name = ""
                self._same_tool_error_consecutive = 0
                had_prior_same_tool = False
                self._last_error_signature = ""
                self._identical_error_consecutive = 0
                self._tool_not_found_consecutive = 0
                batch_not_found_tools.clear()

                if tool_access_resolver is not None:
                    access = str(tool_access_resolver(effective_name) or "read").strip().lower()
                    is_write = access in {"write", "mutate", "propose", "author_action"}
                else:
                    is_write = _looks_like_write_tool(effective_name, details_map)

                if is_write:
                    self._readonly_call_window.clear()
                else:
                    window_cap = max(2, int(self.readonly_window_size))
                    self._readonly_call_window.append(signature)
                    if len(self._readonly_call_window) > window_cap:
                        self._readonly_call_window = self._readonly_call_window[-window_cap:]
                    repeat_count = self._readonly_call_window.count(signature)
                    if repeat_count >= max(2, int(self.max_readonly_window_repeats)):
                        raise AgentLoopCircuitOpen(
                            "duplicate_tool_call",
                            f"Agent 在最近 {len(self._readonly_call_window)} 次只读调用中重复查询相同内容 {repeat_count} 次（{effective_name}），已停止以避免循环。",
                        )

        if turn_successes > 0:
            self._failed_turns_consecutive = 0
            self._plot_shape_failures = 0
        elif turn_errors > 0:
            self._failed_turns_consecutive += 1
            self._plot_shape_failures = self._plot_shape_failures + 1 if plot_shape_error else 0
            if self._failed_turns_consecutive >= max(2, int(self.max_failed_turns_consecutive)):
                # Only extend the default all-failed-turn limit once per run, for
                # isolated plot argument failures. Duplicate, tool, dispatch and
                # mutation limits still apply before this point.
                if (
                    self.max_failed_turns_consecutive == 3
                    and self._plot_shape_failures == self._failed_turns_consecutive
                    and not self._plot_correction_used
                ):
                    self._plot_correction_used = True
                    return
                raise AgentLoopCircuitOpen(
                    "repeated_tool_error",
                    f"Agent 已连续 {self._failed_turns_consecutive} 轮工具调用全部失败，已停止以避免死循环。",
                )


def _offloaded_tool_result(
    result: Any,
    *,
    tool_context: "AgentToolContext",
    definition: "ToolDefinition",
    tool_call_id: str,
) -> dict[str, Any] | None:
    """C4（作者定 B 表 + W1）：超限结果**先存原文**，再把模型看到的那一段换成有界视图。

    返回 `None` 表示"这一次没能定形"（没有账本、存不进去、视图装不下这个工具的上限），调用方
    退回宿主原来的 `payload_too_large` —— **绝不发一个读不回来的引用**。

    只对**超过这个工具上限**的结果生效（包的 `bounded_tool_output` 自己也会拒绝"没超却来截"）。
    """

    journal = getattr(tool_context, "operation_journal", None)
    if journal is None or not tool_context.session_id:
        return None
    from .agent_child_scope import child_artifact_scope
    from .agent_runtime.tool_output_store import bounded_view_for_result
    content = json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)
    limit = int(definition.max_result_chars)
    # 二次 JSON 转义（content 里的双引号/反斜杠/换行放进 payload["content"][0]["text"] 后会膨胀 15%–30%）
    # 可能导致初次视图超限；先按转义比例估算初始上限，若仍超限则最多自适应收紧 3 次。
    escaped_len = len(json.dumps(content, ensure_ascii=False))
    escape_ratio = max(1.0, escaped_len / max(1, len(content)))
    effective_cap = limit if escape_ratio <= 1.02 else int((limit / escape_ratio) * 0.96)
    child_scope = child_artifact_scope(tool_context)
    call_id = str(tool_call_id or definition.name)
    context_window = getattr(tool_context, "model_context_window", None)
    for _attempt in range(4):
        if effective_cap <= 0:
            return None
        try:
            view = bounded_view_for_result(
                content,
                journal=journal,
                session_id=tool_context.session_id,
                turn_id=tool_context.turn_id,
                call_id=call_id,
                tool_name=definition.name,
                result_cap=effective_cap,
                # RB02：孩子那一跑的原文签给**这一个孩子**（同一事务里落签发记录），
                # 父任务自己的结果签给会话。
                child=child_scope,
                context_window=context_window,
            )
        except Exception:  # noqa: BLE001 - "存不进去"是这条结果的失败，不是回合的失败
            return None
        payload = {
            "content": [{"type": "text", "text": view.text}],
            "details": {
                "tool": definition.name,
                "bounded_output": dict(view.as_dict()),
            },
        }
        actual_size = serialized_size(payload)
        if actual_size <= limit:
            return payload
        next_cap = int(effective_cap * (limit / actual_size) * 0.9)
        if next_cap >= effective_cap:
            next_cap = effective_cap - 1
        effective_cap = next_cap
    return None


def _bounded(value: Any, max_chars: int) -> Any:
    """Keep tool returns useful to the model without leaking huge documents."""

    return bounded_value(value, max_chars)


# Shared filtering is implemented in agent_tool_scope_filters and re-exported below.






def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_tool_args(value: Any) -> Any:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return value
    if isinstance(value, Mapping):
        return {str(key): _canonical_tool_args(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_tool_args(item) for item in value]
    return value


def _tool_args_hash(value: Any) -> str:
    serialized = json.dumps(
        _canonical_tool_args(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _freeze_approval_baseline(preview: Mapping[str, Any], raw_args: Any) -> dict[str, Any]:
    """Attach the canonical call fingerprint and immutable preview digest."""

    frozen = dict(preview)
    baseline = dict(frozen.get("approval_baseline") or {})
    baseline.setdefault(
        "target_id",
        frozen.get("chapter_id") or frozen.get("entity_id") or frozen.get("target"),
    )
    baseline["args_hash"] = _tool_args_hash(raw_args)
    baseline.pop("preview_hash", None)
    digest = _tool_args_hash(
        {
            "target_id": baseline.get("target_id"),
            "baseline": baseline,
            "preview": {
                key: frozen.get(key)
                for key in (
                    "operation",
                    "before",
                    "after",
                    "changed_fields",
                    "before_hash",
                    "after_hash",
                    "diff",
                    "source",
                    "request",
                )
                if key in frozen
            },
            "mcp_binding": frozen.get("mcp_binding"),
            "server": frozen.get("server"),
            "remote_tool": frozen.get("remote_tool"),
            "effects": frozen.get("effects"),
        }
    )
    baseline["preview_hash"] = digest
    frozen["approval_baseline"] = baseline
    return frozen


def _author_constraints(tool_context: AgentToolContext) -> frozenset[str]:
    """A frozen declaration can never override a later answer or a parent veto."""
    limits = snapshot_constraints(tool_context.context_snapshot)
    # Durable turns (including plan steps and children) share the interaction
    # journal. Standalone domain calls keep their own source verification.
    read = getattr(tool_context.operation_journal, "live_author_constraints", None)
    if not callable(read):
        return limits
    try:
        return limits.union(read(tool_context.session_id, tool_context.turn_id))
    except Exception as exc:
        raise ToolRejected("author_constraint_unavailable: 无法核对本轮作者限制，写入已暂停。") from exc


def _narrative_kind_for_limits(name: str, context: AgentToolContext | None, args: Any) -> str:
    if name == "create_story_setting_run":
        return "setting"
    if name == "create_story_narrative_run":
        return str(getattr(args, "kind", ""))
    if context is None or not getattr(args, "run_id", None):
        return ""
    # Read the project's durable target without syncing a job before permission.
    try:
        run = _narrative_store(context).get_run(args.run_id, sync_job=False)
        job = run.get("job")
        kind = str(run.get("kind") or "")
        if isinstance(job, Mapping) and job.get("task") == f"story.{kind}":
            return kind
    except Exception:
        pass
    return ""


def _author_constraint_rejection(
    definition: ToolDefinition, constraints: frozenset[str], *,
    context: AgentToolContext | None = None, args: Any = None,
) -> str:
    if context is not None and context.context_snapshot.get("voice_target") and definition.name == "stage_material_change":
        from .story_character_profile_rules import VOICE_FIELDS
        from .story_creation_guidance import validate_voice_target

        target = context.context_snapshot["voice_target"]
        profile = args.changes.get("profile")
        if (args.entity_id != target or args.effective_position_id is not None or set(args.changes) != {"profile"}
                or not isinstance(profile, Mapping) or not profile
                or not set(profile).issubset({f"builtin:{key}" for key in VOICE_FIELDS})):
            return "voice_scope_invalid: 本轮只能为所选角色拟定声音卡。"
        try:
            revision = validate_voice_target(context.store, context.context_snapshot)
        except ValueError as exc:
            return str(exc)
        if args.source_revision != revision:
            return "voice_source_stale: 请重新核对角色资料和版本。"
    if not constraints or definition.access == "read":
        return ""
    effects = set(effective_tool_effects(definition) or ())
    if "no_write" in constraints:
        return "author_constraint_no_write: 作者已要求本轮不写入，不能暂存或修改内容。"
    narrative_kind = ""
    if (
        definition.name in {"create_story_narrative_run", "create_story_setting_run", "run_story_narrative"}
        and constraints & {"no_manuscript_write", "no_material_write", "no_blueprint_write"}
    ):
        narrative_kind = _narrative_kind_for_limits(definition.name, context, args)
        if narrative_kind not in {"draft", "setting", "outline", "direction", "review"}:
            return "author_constraint_unavailable: 无法核对叙事任务的写入目标，已暂停执行。"
    if "no_manuscript_write" in constraints and (
        narrative_kind == "draft"
        or definition.category in {"story.chapter.drafts", "story.write", "story.chapters"}
        or "document_write" in effects
        or definition.name in {
            "stage_chapter_change", "stage_semantic_refactor", "stage_story_draft_candidate",
            "write_file", "apply_patch", "run_bash",
        }
    ):
        return "author_constraint_no_manuscript_write: 作者已要求本轮不写正文。"
    if "no_material_write" in constraints and (
        narrative_kind == "setting"
        or definition.category in {"story.materials.write", "story.materials.apply", "story.proposals", "story.propose"}
        or definition.name in {"stage_story_setting_candidates", "write_file", "apply_patch", "run_bash"}
    ):
        return "author_constraint_no_material_write: 作者已要求本轮不写资料。"
    if "no_blueprint_write" in constraints and (
        narrative_kind == "outline" or definition.category in {"blueprint.propose", "story.style.propose"}
    ):
        return "author_constraint_no_blueprint_write: 作者已要求本轮不写蓝图。"
    if "candidate_only" in constraints and (
        effects not in ({"candidate_write"}, {"audit_write"}) or definition.name == "reject_story_proposals"
    ):
        return "author_constraint_candidate_only: the author allowed reviewable candidates only"
    if "candidate_write" in effects and "no_candidate" in constraints:
        return "author_constraint_no_candidate: the author explicitly forbade staging a candidate this turn"
    return ""


def _confirmed_adoption_baseline(
    tool_context: AgentToolContext,
    definition: ToolDefinition,
    journal: Any,
) -> Mapping[str, Any] | None:
    """Return the server-recorded author confirmation that covers this adoption.

    The record is written only from the author's own message and only when its
    adoption reference resolves to exactly one pending batch, so it counts as the
    author's decision in every mode; without it `ask` falls back to the concrete
    preview plus a persisted author decision.
    """

    if definition.access != "author_action":
        return None
    getter = getattr(journal, "get_author_confirmation", None)
    if not callable(getter):
        return None
    record = getter(turn_id=tool_context.turn_id, action=definition.name)
    if not isinstance(record, Mapping) or str(record.get("status") or "") != "active":
        return None
    if str(record.get("session_id") or "") != tool_context.session_id:
        return None
    scope = record.get("scope")
    if not isinstance(scope, Mapping) or str(scope.get("action") or "") != definition.name:
        return None
    versions = scope.get("proposal_versions")
    if not isinstance(versions, Mapping) or not versions:
        return None
    baseline: dict[str, Any] = {
        "author_confirmation_id": str(record.get("id") or ""),
        "proposal_versions": {str(key): str(value) for key, value in versions.items()},
        "confirmation_source": "author_message",
    }
    fingerprints = scope.get("source_fingerprints")
    if isinstance(fingerprints, Mapping):
        baseline["source_fingerprints"] = {
            str(key): str(value) for key, value in fingerprints.items()
        }
    return baseline


_VERSION_BOUND_TOOLS = frozenset(
    {
        "create_material_extension_field",
        "stage_entity_change",
        "stage_relationship_change",
        "stage_fact_change",
        "stage_thread_change",
        "stage_material_change",
        "stage_chapter_change",
        "manage_chapter",
        "refactor_story_semantics",
        "stage_semantic_refactor",
        "write_chapter",
        "write_entity_change",
        "write_relationship_change",
        "write_fact_change",
        "write_material_change",
        "write_thread_change",
    }
)


def _bind_approved_revision_args(
    tool_name: str, args: BaseModel, baseline: Mapping[str, Any], raw_args: Mapping[str, Any]
) -> BaseModel:
    """Use the durable server preview as the write baseline, never a fresh read."""

    if tool_name not in _VERSION_BOUND_TOOLS:
        return args
    expected_hash = str(baseline.get("args_hash") or "")
    if not expected_hash or expected_hash != _tool_args_hash(raw_args):
        raise ToolRejected("approval_stale: approved arguments no longer match the frozen preview")
    # Semantic edits target the chapter. The referenced entity is independently
    # bound by the full argument hash and semantic input fingerprint.
    requested_target = args.chapter_id if isinstance(args, StageSemanticRefactorArgs) else next(
        (
            str(getattr(args, field) or "")
            for field in ("entity_id", "relationship_id", "fact_id", "thread_id", "chapter_id")
            if getattr(args, field, None)
        ),
        "",
    )
    frozen_target = str(baseline.get("target_id") or "")
    if requested_target and frozen_target and requested_target != frozen_target:
        raise ToolRejected("approval_stale: approved target differs from the frozen preview")

    updates: dict[str, Any] = {}

    def bind_revision(field: str, baseline_value: Any, *, required: bool = True) -> None:
        frozen_value = str(baseline_value or "")
        supplied = str(getattr(args, field, None) or "")
        if required and not frozen_value:
            raise ToolRejected("approval_stale: approved preview has no version baseline; reapproval required")
        if supplied and frozen_value and supplied != frozen_value:
            raise ToolRejected("approval_stale: supplied revision differs from the approved preview")
        if frozen_value:
            updates[field] = frozen_value

    if isinstance(args, StageEntityChangeArgs) and args.action in {"update", "delete"}:
        bind_revision("expected_revision_id", baseline.get("entity_revision") or baseline.get("record_revision"))
        bind_revision("expected_updated_at", baseline.get("record_updated_at"), required=False)
    elif isinstance(args, (StageRelationshipChangeArgs, StageFactChangeArgs, StageThreadChangeArgs)) and args.action in {"update", "delete"}:
        bind_revision("expected_revision_id", baseline.get("record_revision"))
    elif isinstance(args, StageChapterChangeArgs):
        if args.action in {"update", "archive"}:
            bind_revision("expected_revision_id", baseline.get("chapter_revision_id") or baseline.get("record_revision"))
            bind_revision("expected_updated_at", baseline.get("record_updated_at"), required=False)
            if args.content is not None and not baseline.get("file_fingerprint"):
                raise ToolRejected("approval_stale: approved chapter preview has no file fingerprint; reapproval required")
    elif isinstance(args, StageMaterialChangeArgs):
        bind_revision("source_revision", baseline.get("entity_revision"))
    elif isinstance(args, WriteChapterArgs):
        bind_revision("expected_revision_id", baseline.get("chapter_revision_id") or baseline.get("record_revision"))
    elif isinstance(args, StageSemanticRefactorArgs):
        bind_revision("expected_revision_id", baseline.get("chapter_revision_id") or baseline.get("record_revision"))
        bind_revision("expected_input_fingerprint", baseline.get("semantic_input_fingerprint"))
    return args.model_copy(update=updates) if updates else args


def _operation_result(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return value
    return bounded_value(dict(value), 12_000)


def operation_identity(
    *,
    session_id: str,
    turn_id: str,
    tool_call_id: str,
    args: Mapping[str, Any] | Any,
) -> str:
    """一具 operation 身份，两种授权模式共用（P08 第 1 片）。

    参数指纹必须在里面：`tool_call_id` 由 provider 决定，而同一个回合里出现两个
    复用同一 call id、内容不同的调用是合法形状 —— 少了这一维，第二笔会被幂等短路成
    第一笔的已存结果（既没执行、也没报错）。旧实现里审批模式不带指纹、auto/full 带，
    于是「同一笔写」在两种模式下不是同一个定义。
    """

    return f"{session_id}:{turn_id}:{tool_call_id}:{_tool_args_hash(args)[:16]}"


def _tool_failure_message(exc: Exception) -> str:
    """Expose a stable, non-secret error code to the model after tool failure."""

    message = str(exc).strip() or "工具执行失败"
    code = str(getattr(exc, "code", "") or "").strip()
    if code and code not in message:
        return f"{code}: {message}"
    return message


def _commit_approved_story_proposal(ctx: AgentToolContext, result: Any) -> Any:
    """Turn one author-approved typed proposal into a Story Commit."""
    if not isinstance(result, Mapping) or not result.get("proposal_id"):
        return result
    proposal_id = str(result["proposal_id"])
    proposal = ctx.store.get_proposal(proposal_id)
    if proposal is None:
        raise StoryStateError("approved story proposal not found")
    message = str(proposal.get("commit_message") or "Agent 已确认的故事变更").strip()
    committed = ReviewService(ctx.store, notes_root=ctx.notes_root).commit_agent_proposal(
        proposal_id=proposal_id,
        message=message,
    )
    affected = dict(result.get("affected") or {})
    applied = committed.get("applied") if isinstance(committed, Mapping) else None
    if isinstance(applied, Mapping):
        for resource_key, id_key in (
            ("entity", "entity_id"),
            ("relationship", "relationship_id"),
            ("fact", "fact_id"),
            ("thread", "thread_id"),
            ("chapter", "chapter_id"),
        ):
            resource = applied.get(resource_key)
            if isinstance(resource, Mapping) and resource.get("id"):
                affected[id_key] = resource["id"]
    before_hash = _tool_args_hash(proposal.get("before") or {})
    after_hash = _tool_args_hash(proposal.get("after") or {})
    response = {
        **dict(result),
        "affected": affected,
        "status": "committed",
        "commit_id": committed["commit"]["id"],
        "applied": _bounded(committed.get("applied") or {}, 24_000),
        "before_hash": before_hash,
        "after_hash": after_hash,
        "message": "作者已确认，故事正典已更新并记录为 Story Commit。",
    }
    chapter_id = str(affected.get("chapter_id") or "")
    if chapter_id:
        link = blueprint_link(f"chapter:{chapter_id}")
        if link is not None:
            response["blueprint_link"] = link
    return response


def _diff_preview(before: str, after: str, path: str, *, limit: int = 12_000) -> str:
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"{path} (before)",
            tofile=f"{path} (after)",
            n=3,
        )
    )
    return diff[:limit] + ("\n…" if len(diff) > limit else "")




















class AgentToolRegistry:
    """Single runtime registry and authorization gateway for Agent tools."""

    def __init__(self, definitions: list[ToolDefinition] | None = None) -> None:
        self._definitions: dict[str, ToolDefinition] = {}
        self._external_count = 0
        for definition in definitions or []:
            self.register(definition)

    def register(self, definition: ToolDefinition) -> None:
        name = str(definition.name).strip()
        if not name:
            raise ValueError("tool name is required")
        if name in self._definitions:
            raise ValueError(f"duplicate StoryIDE agent tool: {name}")
        self._definitions[name] = definition
        if definition.bound_external:
            self._external_count += 1
        # Avoid changing the schema and checkpoint fingerprint for ordinary
        # registries. A large deployment gets one stable search schema, never
        # an enum containing all of its external tools.
        if self._external_count > EXTERNAL_PREFETCH_LIMIT:
            discovery = self._definitions.get("request_tool_capabilities")
            if discovery and discovery.args_model is RequestToolCapabilitiesArgs:
                # Three status rows repeat both the binding ID and up to 240
                # characters of provider call ID. Keep their routing data inline.
                self._definitions[discovery.name] = replace(
                    discovery, args_model=ExternalDiscoveryArgs, max_result_chars=4_000,
                )

    def get(self, name: str) -> ToolDefinition:
        try:
            return self._definitions[name]
        except KeyError as exc:
            raise KeyError(f"unknown StoryIDE agent tool: {name}") from exc

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(self._definitions.values())

    def legacy_definitions(self) -> tuple[ToolDefinition, ...]:
        """Return registered compatibility adapters excluded from Agent UI."""

        return tuple(definition for definition in self._definitions.values() if definition.legacy)

    def preview_call(
        self,
        name: str,
        context: AgentToolContext,
        raw_args: Mapping[str, Any] | str | None,
        *,
        operation_id: str,
    ) -> dict[str, Any]:
        """Build a server-owned approval preview without executing a tool."""

        definition = self.get(name)
        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args)
            except json.JSONDecodeError as exc:
                raise ValueError("tool arguments are not valid JSON") from exc
        else:
            parsed_args = dict(raw_args or {})
        args = validate_tool_arguments(definition, parsed_args)
        preview: Mapping[str, Any]
        if definition.preview is None:
            preview = {
                "operation": definition.name,
                "summary": definition.description,
                "target": definition.name,
                "risk": definition.risk_level,
                "reversible": definition.access == "propose",
            }
            if definition.name in JOURNALED_REPORTS and context.context_snapshot.get("_intent_policy_version") == 1:
                target = str(args.chapter_id or context.context_snapshot.get("chapter_id") or "").strip()
                if not target:
                    raise ToolRejected("chapter_id_required: 请指定本次报告的目标章节。")
                preview = {**preview, "target": target}
        else:
            preview = definition.preview(context, args)
        binding_metadata = dict(getattr(definition, "binding_metadata", None) or {})
        result = {
            "operation_id": operation_id,
            "tool_name": definition.name,
            "category": definition.category,
            "access": definition.access,
            **dict(preview),
            # 作者审批卡片与 operation 记录看到同一份冻结绑定（不含凭据/连接句柄）。
            **({"mcp_binding": binding_metadata} if binding_metadata else {}),
        }
        return _freeze_approval_baseline(result, parsed_args)

    async def invoke_tool_neutral(
        self,
        name: str,
        tool_context: AgentToolContext,
        tool_call_id: str,
        raw_args: Mapping[str, Any],
    ) -> Any:
        """网关的唯一入口：往外只抛 `agent_tool_outcomes` 里的中立结果。

        P07 时这一层还做一次「框架异常 → 中立类型」的翻译；P10 移除旧模型循环之后，
        `_invoke_definition` 自己就只抛中立类型，这里剩下的是**入口职责**：把
        `tool_call_id` 落进处理器看到的 context。处理器看到的 `tool_call_id` 必须由这里带上：
        旧引擎那条路是 `replace(ctx.deps, tool_call_id=ctx.tool_call_id)`，core 那条路以前只把
        id 传给记账、ctx 里留的是 None —— 读 `ctx.tool_call_id` 的处理器会静默拿到空值。
        """

        definition = self.get(name)
        return await self._invoke_definition(
            definition,
            replace(tool_context, tool_call_id=tool_call_id),
            tool_call_id,
            dict(raw_args),
        )

    async def _invoke_definition(
        self,
        _definition: ToolDefinition,
        tool_context: AgentToolContext,
        tool_call_id: str,
        raw_args: Mapping[str, Any],
    ) -> Any:
        """本构建唯一的一段工具网关。

        授权判定、args 指纹与 preview 冻结、operation 幂等、lease/unknown 结算、
        结果大小限制只有一份实现；两遍网关是 0.4.0 之后最先腐坏的形状。
        """
        if serialized_size(raw_args) > MAX_TOOL_ARGS_CHARS:
            raise ToolRejected(f"payload_too_large: tool arguments exceed {MAX_TOOL_ARGS_CHARS} characters")
        # P1-T03：买断能力闸门。放在**参数校验之前** —— 免费档缺的是"这项能力"，
        # 不是"这一次参数写错了"；也放在授权判定之前，免得作者去点一张无用的审批卡。
        # `licensing.enforce` 默认 false，因此默认部署在这里一次都不会命中。
        from .licensing_gate import capability_denied, capability_for_tool, denial_detail

        _capability = capability_for_tool(_definition.name)
        if _capability and capability_denied(_capability):
            _detail = denial_detail(_capability)
            raise ToolRejected(f"license_required: {_detail['message']}")
        from .story_creation_guidance import workflow_allows_tool
        if not workflow_allows_tool(tool_context.context_snapshot, _definition):
            raise ToolRejected("workflow_read_only: 当前正在讨论创作步骤，请使用作者选定的审阅或维护入口。")
        if _definition.name in {"stage_blueprint_proposal", "stage_style_profile", "read_blueprint"}:
            from .agent_tool_blueprints import verify_book_turn
            verify_book_turn(tool_context)
        args = validate_tool_arguments(_definition, raw_args)
        from .agent_plot_flow import check_plot_tool
        check_plot_tool(tool_context, _definition, args)
        if tool_context.context_snapshot.get("creative_team") and not tool_context.context_snapshot.get("_plot_phase"):
            from .agent_creative_team import check_creative_tool

            check_creative_tool(tool_context, _definition)
        versioned = tool_context.context_snapshot.get("_intent_policy_version") == 1
        effectful = _definition.access != "read" or (
            versioned and bool(effective_tool_effects(_definition, raw_args))
        )
        journal_report = versioned and _definition.name in JOURNALED_REPORTS
        needs_journal = _definition.requires_approval or _definition.access == "author_action" or journal_report
        inspected_receipt: Mapping[str, Any] | None = None
        if versioned and _definition.name in {"ask_story_direction", "draw_cards"}:
            chapter_id = str(args.chapter_id or tool_context.context_snapshot.get("chapter_id") or "").strip()
            if tool_context.loop_guard is None or not tool_context.loop_guard.inspected_chapter(chapter_id):
                raise AgentPlanPhaseViolation(
                    "Agent 在读取本章上下文前尝试生成故事走向问题，已阻止本次提问。"
                )
        if tool_context.loop_guard is not None and not versioned:
            # A model can have the current target in a previous turn's
            # history and still skip the fresh read required by the
            # current write plan. Every mutating tool with a bounded
            # preview can perform that inspection server-side. This is
            # a consistency check, not a permission bypass.
            if (
                _definition.access != "read"
                and _definition.preview is not None
                and tool_context.loop_guard.require_inspection
                and not tool_context.loop_guard.inspection_complete
            ):
                try:
                    if tool_context.operation_journal is not None and _definition.requires_approval:
                        inspected_receipt = tool_context.operation_journal.find_applied_operation(
                            turn_id=tool_context.turn_id,
                            tool_name=_definition.name,
                            args_hash=_tool_args_hash(raw_args),
                        )
                    if inspected_receipt is None:
                        _definition.preview(tool_context, args)
                except Exception as exc:
                    raise ToolRejected(_tool_failure_message(exc)) from exc
                tool_context.loop_guard.mark_server_inspection()
            if (
                _definition.name in {"ask_story_direction", "draw_cards"}
                and tool_context.loop_guard.require_inspection
                and not tool_context.loop_guard.inspection_complete
            ):
                raise AgentPlanPhaseViolation(
                    "Agent 在读取本章上下文前尝试生成故事走向问题，已阻止本次提问。"
                )
        # 2026-11-28：**现读**模式，不用回合开始时的快照。作者可能在审批卡上
        # 停几分钟、期间把 `ask` 改成 `full` —— 那之后的调用该按新模式判定。
        authorization = decide_tool_authorization(
            _definition,
            live_authorization_mode(
                tool_context,
                require_live=_definition.access != "read" and (
                    versioned or "_child_artifact_scope" in tool_context.context_snapshot
                ),
            ),
        )
        # A previously declared command can outlive full access. No approval
        # card can restore that scope, so reject only this call before journaling.
        if _definition.name == "run_bash" and authorization.mode != "full":
            raise ToolRejected("authorization_hidden: 执行命令需要当前会话的「完全访问」权限，命令未执行。")
        # Custom-agent memory_write_mode enforcement (read_only / ask / auto).
        if _definition.name in {"propose_agent_memory", "forget_agent_memory"}:
            mem_write_mode = str(
                tool_context.context_snapshot.get("_agent_memory_write_mode") or ""
            ).strip().lower()
            custom_agent_id = str(
                tool_context.context_snapshot.get("_custom_agent_id") or ""
            ).strip()
            if mem_write_mode == "read_only":
                raise ToolRejected(
                    "memory_read_only: 当前智能体处于只读记忆模式（memory_write_mode=read_only），禁止写入或删除记忆。"
                )
            if custom_agent_id and mem_write_mode == "ask":
                authorization = replace(
                    authorization,
                    allowed=False,
                    requires_user_approval=True,
                    reason="agent_memory_ask_requires_approval",
                )
            elif custom_agent_id and mem_write_mode == "auto":
                authorization = replace(
                    authorization,
                    allowed=True,
                    requires_user_approval=False,
                    reason="agent_memory_auto_isolated",
                )
            if (
                custom_agent_id
                and mem_write_mode == "ask"
                and tool_context.operation_journal is None
                and authorization.requires_user_approval
            ):
                binding = tool_context.approved_interactions.get(tool_call_id)
                if not binding or binding.get("status") != "resolved":
                    if tool_context.defer_unapproved:
                        raise ToolDeferred(
                            "approved interaction is missing or stale",
                            metadata={"kind": "approval", "reason": "agent_memory_ask_requires_approval"},
                        )
                    raise ToolRejected("approved interaction is missing or stale")
        constraint_rejection = _author_constraint_rejection(
            _definition, _author_constraints(tool_context) if _definition.access != "read" else frozenset(),
            context=tool_context, args=args,
        )
        if constraint_rejection:
            # An explicit author boundary is not a routing decision: it holds
            # even after capability discovery made this tool available.
            raise ToolRejected(constraint_rejection)
        # Plan §4 / YMC16：执行一个「本回合从未声明」的工具是协议不一致，不是审批问题。清单是
        # 服务端记录「模型被允许看见什么」的唯一凭据。**外部工具（MCP）读写都受这条约束**：
        # 远端调用即使只读也带着凭据与网络成本，未声明就不该发出去；本地读工具维持既有行为
        # （它们不改变授权面，且历史回合里被裁剪的声明不应让已发生的读无法重放）。
        enforce_declaration = effectful or _definition.category in {"mcp.external", "plugin"}
        if enforce_declaration:
            declared = tool_context.context_snapshot.get("tool_exposure_manifest")
            selected = declared.get("selected_tool_names") if isinstance(declared, Mapping) else None
            if isinstance(selected, (list, tuple)) and _definition.name not in selected:
                raise ToolRejected(
                    f"tool_not_declared: {_definition.name} is not part of this turn's declared batch"
                )
        if versioned and effectful and tool_context.loop_guard is not None and tool_context.loop_guard.unresolved_operation:
            # A domain write might have no gateway operation row. The harness
            # still drains sibling calls before it sees the terminal outcome.
            raise ToolRejected("outcome_unknown: 本轮已有操作缺少可核对的回执，后续操作已停止。")
        if versioned and effectful and tool_context.loop_guard is not None and tool_context.loop_guard.narrative_failed:
            raise NarrativeExecutionStopped("叙事任务未完成，本轮后续操作已停止。")
        if effectful and tool_context.operation_journal is not None:
            # 本回合已经有一笔「效果未知」的写：在它拿到业务证据之前，任何后续写都不发。
            # 读仍然允许（证据核对要读），模型也不会在这一跑里被继续驱动。
            has_unknown = getattr(
                tool_context.operation_journal, "has_unknown_outcome_operation", None
            )
            if callable(has_unknown) and has_unknown(tool_context.turn_id):
                raise ToolRejected(
                    "outcome_unknown: an earlier write in this turn may have happened; "
                    "reconcile it with business evidence before dispatching more writes"
                )
        if effectful and tool_context.is_cancelled is not None and tool_context.is_cancelled():
            # 作者按了停止之后，**还没开始**的写不许开始。放在授权判定之后、`create_operation`
            # 之前，而且在 journal 分支之外：这条规则不该只在「要审批」的工具上成立，
            # 也不该由 handler 自觉 —— 今天全仓只有 `run_bash` 自己看了这个标志。
            # 一笔没开始的写不留待对账的 operation 行（那会被恢复报成 unknown）。
            raise ToolCancelled("The Agent run was cancelled before this write started.")
        binding = tool_context.approved_interactions.get(tool_call_id)
        checkpoint_resume = (
            str(tool_context.context_snapshot.get("resume_recovery_mode") or "") == "checkpoint_resume"
        )

        def approval_metadata() -> dict[str, str]:
            metadata = {"kind": "approval"}
            if checkpoint_resume:
                metadata["revalidation_code"] = "approval_revalidation_required"
            return metadata

        operation_id = ""
        approval_preview: Mapping[str, Any] = {}
        journal = tool_context.operation_journal

        if versioned and _definition.access != "read":
            if needs_journal and (journal is None or (not journal_report and _definition.preview is None)):
                raise ToolRejected("operation_journal_unavailable: 缺少可验证的操作记录或预览。")
            if not needs_journal and (_definition.name not in DOMAIN_RECEIPT_KEYS or not tool_call_id):
                raise ToolRejected("effect_binding_missing: 这次写入没有可核对的领域操作标识。")

        if _definition.access == "author_action" and journal is None:
            raise ToolRejected("durable author approval is unavailable for this action")

        def lease_kwargs() -> dict[str, Any]:
            if tool_context.worker_id and tool_context.lease_token:
                return {
                    "attempt_id": tool_context.attempt_id,
                    "worker_id": tool_context.worker_id,
                    "lease_token": tool_context.lease_token,
                }
            return {}

        def lease_is_valid() -> bool:
            return tool_context.lease_is_valid is None or bool(tool_context.lease_is_valid())

        if journal is not None and needs_journal:
            expected_args_hash = _tool_args_hash(raw_args)
            confirmation_baseline = _confirmed_adoption_baseline(
                tool_context, _definition, journal
            )
            if authorization.requires_user_approval and confirmation_baseline is None:
                if not binding or binding.get("status") != "resolved":
                    if tool_context.defer_unapproved:
                        # Python core 没有框架的 deferred-tool 机制：「等作者」必须由这座网关
                        # 说出口，而不是抛一个让模型自己重试的失败。作者已经拒绝过的那一笔
                        # 绝不再问一次 —— 重新提问等于把作者的拒绝吞掉。
                        declined = tool_context.declined_interactions.get(tool_call_id)
                        if declined is not None:
                            raise ToolRejected(
                                str(declined.get("reason") or "作者拒绝了这个操作。")
                            )
                        raise ToolDeferred(
                            "approved interaction is missing or stale",
                            metadata=approval_metadata(),
                        )
                    raise ToolRejected("approved interaction is missing or stale")
                approved_args_hash = str(binding.get("args_hash") or "")
                if approved_args_hash != expected_args_hash:
                    if checkpoint_resume:
                        raise ToolDeferred(
                            "saved approval cannot be verified against the original tool arguments",
                            metadata=approval_metadata(),
                        )
                    raise ToolRejected("approved tool arguments no longer match the preview")
                approval_preview = binding.get("preview") if isinstance(binding.get("preview"), Mapping) else {}
                operation_id = str(approval_preview.get("operation_id") or "")
            else:
                # Auto/full modes retain the same durable operation
                # journal, but the session grant is the authorization
                # boundary and no second review interaction is created.
                operation_id = operation_identity(
                    session_id=tool_context.session_id,
                    turn_id=tool_context.turn_id,
                    tool_call_id=tool_call_id or _definition.name,
                    args=raw_args,
                )
                try:
                    # An already-applied intent has a durable receipt. Its old
                    # preconditions may no longer hold precisely because it
                    # succeeded (e.g. a newly created type now exists). Reuse
                    # that preview; the common receipt path below never writes.
                    applied = inspected_receipt or journal.find_applied_operation(
                        turn_id=tool_context.turn_id,
                        tool_name=_definition.name,
                        args_hash=expected_args_hash,
                    )
                    approval_preview = applied["preview"] if applied is not None else self.preview_call(
                        _definition.name,
                        tool_context,
                        raw_args,
                        operation_id=operation_id,
                    )
                except Exception as exc:
                    # Preview validation is part of the tool gateway. Keep
                    # project/target failures inside the same neutral outcome
                    # boundary as loop-guard previews, before an operation is
                    # journaled or a handler can mutate anything.
                    raise ToolRejected(_tool_failure_message(exc)) from exc
                if confirmation_baseline is not None:
                    merged_baseline = dict(approval_preview.get("approval_baseline") or {})
                    # The recorded confirmation's scope is the authoritative set:
                    # a just-computed preview must not widen it.
                    merged_baseline.pop("proposal_versions", None)
                    merged_baseline.update(confirmation_baseline)
                    approval_preview = _freeze_approval_baseline(
                        {**dict(approval_preview), "approval_baseline": merged_baseline},
                        raw_args,
                    )
                approval_preview = {
                    **dict(approval_preview),
                    "authorization_mode": authorization.mode,
                    "authorization_reason": (
                        "author_confirmation_recorded"
                        if confirmation_baseline is not None
                        else authorization.reason
                    ),
                    "authorization_grant": (
                        "author_confirmation"
                        if confirmation_baseline is not None
                        else "session"
                    ),
                }
            if not operation_id:
                operation_id = operation_identity(
                    session_id=tool_context.session_id,
                    turn_id=tool_context.turn_id,
                    tool_call_id=tool_call_id or _definition.name,
                    args=raw_args,
                )
            if _definition.name in {"write_file", "apply_patch", "manage_skill"}:
                before_hash = approval_preview.get("before_hash")
                supplied_hash = getattr(args, "expected_hash", None)
                if before_hash is not None and supplied_hash is not None and supplied_hash != before_hash:
                    raise ToolRejected("approved file or Skill arguments no longer match the preview")
                if before_hash is not None:
                    args = args.model_copy(update={"expected_hash": before_hash})
            prior_applied = journal.find_applied_operation(
                turn_id=tool_context.turn_id,
                tool_name=_definition.name,
                args_hash=expected_args_hash,
            )
            if prior_applied is not None:
                if (_definition.name == "stage_blueprint_proposal" and tool_context.context_snapshot.get("_book_settings")
                        and prior_applied["attempt_id"] == tool_context.attempt_id
                        and prior_applied["tool_call_id"] != tool_call_id):
                    raise ToolRejected("本轮全书设定已有待审稿，请打开原提案核对。")
                # Provider call IDs are transport labels. Replaying the exact
                # same registered tool and complete argument fingerprint in a
                # retry must return its receipt even if the provider generated
                # a new ID. Similar names or partially matching arguments do
                # not qualify.
                result = prior_applied.get("result")
                if isinstance(result, Mapping) and result.get("reconciled_as") == "applied":
                    # 业务证据已经证明这一笔落地：给模型一份可读回执，绝不重新派发远端写。
                    result = {
                        "status": "applied",
                        "reconciled_from_evidence": True,
                        "evidence": dict(result.get("evidence") or {}),
                    }
                if versioned:
                    (tool_context.loop_guard or ToolLoopGuard()).verify_replay(prior_applied)
                elif tool_context.loop_guard is not None:
                    tool_context.loop_guard.mark_server_verification()
                if tool_context.loop_guard is not None:
                    tool_context.loop_guard.observe_result(
                        result,
                        tool_name=_definition.name,
                        read_only=False,
                        raw_args=raw_args,
                    )
                if serialized_size(result) > _definition.max_result_chars:
                    offloaded = _offloaded_tool_result(
                        result, tool_context=tool_context, definition=_definition, tool_call_id=tool_call_id
                    )
                    return offloaded if offloaded is not None else payload_too_large(_definition.max_result_chars)
                return _bounded(result, _definition.max_result_chars)
            prior_identity = journal.get_operation(operation_id)
            prior_result = (prior_identity or {}).get("result")
            if (
                prior_identity is not None
                and str(prior_identity.get("status") or "") == "reconciled"
                and isinstance(prior_result, Mapping)
                and prior_result.get("reconciled_as") == "applied"
            ):
                # 业务证据已经证明这一笔落地：复用回执，绝不再派发一次。
                receipt = {
                    "status": "applied",
                    "reconciled_from_evidence": True,
                    "evidence": dict(prior_result.get("evidence") or {}),
                }
                return _bounded(receipt, _definition.max_result_chars)
            if (
                prior_identity is not None
                and str(prior_identity.get("status") or "") == "reconciled"
                and isinstance(prior_result, Mapping)
                and prior_result.get("reconciled_as") == "not_applied"
            ):
                if authorization.requires_user_approval:
                    # A prior approval covered the original preview/baseline only.
                    # Never replay it silently or refresh its preview/baseline on
                    # a retry after reconciliation proved non-application.
                    reason = (
                        "reconciled_not_applied_reapproval_required: prior operation "
                        "was reconciled as not_applied; reapproval with a fresh preview is required"
                    )
                    if bool(tool_context.defer_unapproved):
                        raise ToolDeferred(reason, metadata=approval_metadata())
                    raise ToolRejected(reason)
                # In session-grant (auto/full) mode, a proven non-application is
                # safe to execute as a new attempt while keeping the old terminal
                # journal row immutable.
                operation_id = operation_identity(
                    session_id=tool_context.session_id,
                    turn_id=tool_context.turn_id,
                    tool_call_id=f"{tool_call_id or _definition.name}:retry:{tool_context.attempt_id}",
                    args=raw_args,
                )
                approval_preview = self.preview_call(
                    _definition.name,
                    tool_context,
                    raw_args,
                    operation_id=operation_id,
                )
                approval_preview = {
                    **dict(approval_preview),
                    "authorization_mode": authorization.mode,
                    "authorization_reason": authorization.reason,
                    "authorization_grant": "session",
                }
            binding_metadata = dict(getattr(_definition, "binding_metadata", None) or {})
            existing_binding = approval_preview.get("mcp_binding")
            if isinstance(existing_binding, Mapping):
                if binding_metadata:
                    compare_keys = (
                        "server_id",
                        "remote_tool",
                        "alias",
                        "tool_version",
                        "config_revision",
                        "secret_revision",
                        "policy_revision",
                        "authorization_scope",
                        "effects",
                    )
                    mismatched = [
                        key
                        for key in compare_keys
                        if existing_binding.get(key) != binding_metadata.get(key)
                    ]
                    if mismatched:
                        stale_reason = (
                            f"approval_stale: mcp_binding changed ({', '.join(mismatched)}); "
                            "reapproval required"
                        )
                        try:
                            if journal.get_operation(operation_id) is not None:
                                journal.update_operation(
                                    operation_id,
                                    status="stale",
                                    error={"code": "approval_stale", "message": stale_reason},
                                    expected_statuses=("planned",),
                                    **lease_kwargs(),
                                )
                        except Exception:
                            pass
                        raise ToolRejected(stale_reason)
                elif authorization.requires_user_approval and existing_binding:
                    stale_reason = "approval_stale: mcp_binding is no longer present; reapproval required"
                    try:
                        if journal.get_operation(operation_id) is not None:
                            journal.update_operation(
                                operation_id,
                                status="stale",
                                error={"code": "approval_stale", "message": stale_reason},
                                expected_statuses=("planned",),
                                **lease_kwargs(),
                            )
                    except Exception:
                        pass
                    raise ToolRejected(stale_reason)
            elif binding_metadata:
                # 冻结绑定进 operation metadata（不含任何凭据/连接句柄）：恢复时拿它和当前
                # 目录/配置/授权 scope 逐项比对，不一致就结构化拒绝，而不是沿用旧审批。
                approval_preview = {
                    **dict(approval_preview),
                    "mcp_binding": binding_metadata,
                }
            operation_attempt_id = str(
                (tool_context.context_snapshot or {}).get("_operation_attempt_id")
                or tool_context.attempt_id
            )
            operation = journal.create_operation(
                operation_id=operation_id,
                turn_id=tool_context.turn_id,
                attempt_id=operation_attempt_id,
                tool_call_id=tool_call_id,
                tool_name=_definition.name,
                args_hash=expected_args_hash,
                status="planned",
                preview=approval_preview,
            )
            if operation.get("status") == "outcome_unknown":
                raise ToolRejected("previous mutating operation has unknown outcome")
            if operation.get("status") == "stale":
                raise ToolRejected("approval_stale: approved preview is stale; reapproval required")
            if operation.get("status") == "applied":
                if versioned:
                    (tool_context.loop_guard or ToolLoopGuard()).verify_replay(operation)
                elif tool_context.loop_guard is not None:
                    tool_context.loop_guard.mark_server_verification()
                return operation.get("result")
            baseline = approval_preview.get("approval_baseline")
            if "approval_baseline" not in approval_preview:
                # Persisted approvals from before preview integrity hashes still
                # carry the author's exact preview and an args hash checked above.
                # Freeze that durable preview once when a resumed call is claimed.
                approval_preview = _freeze_approval_baseline(approval_preview, raw_args)
                baseline = approval_preview.get("approval_baseline")
            tool_context = replace(
                tool_context,
                operation_id=operation_id,
                approval_baseline=dict(baseline) if isinstance(baseline, Mapping) else {},
            )
        effect_key: _EffectKey | None = None
        if tool_context.loop_guard is not None:
            # Admission counts attempts after authorization/preview validation,
            # not commits. A later stale-version rejection still consumes one.
            # Keep intent planned until this gate passes: a stopped call has
            # never reached the handler and must not look like an in-flight write.
            try:
                effect_key = tool_context.loop_guard.before_call(
                    _definition.name,
                    raw_args,
                    mutating=_definition.access != "read" and _definition.category != "agent.delegation",
                    effect_call_id=tool_call_id if versioned else None,
                )
            except (AgentLoopCircuitOpen, AgentPlanBudgetExceeded, AgentPlanPhaseViolation) as stop:
                if journal is not None and operation_id and lease_is_valid():
                    journal.update_operation(
                        operation_id,
                        status="failed",
                        error={"code": stop.code, "message": str(stop)},
                        expected_statuses=("planned",),
                        **lease_kwargs(),
                    )
                raise
        if journal is not None and operation_id:
            journal.update_operation(
                operation_id,
                status="running",
                expected_statuses=("planned",),
                **lease_kwargs(),
            )
        operation_status: str | None = None
        receipt: Mapping[str, Any] | None = None
        try:
            if journal is not None and operation_id:
                frozen_preview = _freeze_approval_baseline(approval_preview, raw_args)
                frozen_baseline = dict(frozen_preview.get("approval_baseline") or {})
                if str(frozen_baseline.get("preview_hash") or "") != str(
                    tool_context.approval_baseline.get("preview_hash") or ""
                ):
                    raise ToolRejected("approval_stale: approved preview integrity changed; reapproval required")
                if _definition.name == "install_attached_skill_archive":
                    # The attachment can be implicit in the turn, so the model
                    # argument hash alone does not identify the approved ZIP.
                    archive_id, archive_hash = _attached_skill_archive(tool_context, args)
                    if (
                        archive_id != approval_preview.get("archive_id")
                        or archive_hash != approval_preview.get("after_hash")
                    ):
                        raise ToolRejected("approval_stale: Skill archive changed after preview")
                args = _bind_approved_revision_args(
                    _definition.name,
                    args,
                    tool_context.approval_baseline,
                    raw_args,
                )
            if ((journal is not None and operation_id) or (versioned and effectful)) and not lease_is_valid():
                raise ToolRejected("approved operation lease is no longer active")
            if versioned and effectful and tool_context.is_cancelled is not None and tool_context.is_cancelled():
                raise ToolCancelled("The Agent run was cancelled before dispatch.")
            result = _definition.handler(tool_context, args)
            if inspect.isawaitable(result):
                result = await result
            if _definition.auto_commit_on_approval and operation_id:
                result = _commit_approved_story_proposal(tool_context, result)
            # YMC04：唯一 settle 处先读**中立结果**。`handler` 返回值不是「成功」的同义词 ——
            # MCP 适配器用返回值表达 failed/unknown，这里必须按它写入账本并投影，而不是
            # 一律记 applied 再把对象 `str()` 给模型。
            neutral = neutral_outcome(result)
            if neutral is not None:
                projected = (
                    neutral.result
                    if neutral.succeeded and neutral.result is not None
                    else {"content": [], "detail": neutral.detail}
                )
                if journal is not None and operation_id and lease_is_valid():
                    if neutral.succeeded:
                        receipt = journal.update_operation(
                            operation_id,
                            status="applied",
                            result=_operation_result(projected),
                            expected_statuses=("running",),
                            **lease_kwargs(),
                        )
                        operation_status = "applied"
                    elif neutral.unknown:
                        journal.update_operation(
                            operation_id,
                            status="outcome_unknown",
                            result=_operation_result(projected),
                            error={
                                "code": "outcome_unknown",
                                "message": neutral.detail[:600],
                            },
                            expected_statuses=("running",),
                            **lease_kwargs(),
                        )
                        operation_status = "outcome_unknown"
                    else:
                        journal.update_operation(
                            operation_id,
                            status="failed",
                            result=_operation_result(projected),
                            error={
                                "code": str(neutral.state),
                                "message": neutral.detail[:600],
                            },
                            expected_statuses=("running",),
                            **lease_kwargs(),
                        )
                        operation_status = "failed"
                if neutral.unknown:
                    raise AgentOutcomeUnknown(operation_id or tool_call_id, neutral.detail)
                if not neutral.succeeded:
                    if neutral.state == "cancelled":
                        raise ToolCancelled(neutral.detail or "cancelled before dispatch")
                    if neutral.state == "deferred":
                        raise ToolDeferred(
                            neutral.detail or "waiting for the author",
                            metadata=dict(neutral.details or {}),
                        )
                    if neutral.state == "invalid_args":
                        raise ToolArgsInvalid(neutral.detail or f"{_definition.name}: invalid arguments")
                    raise ToolRejected(neutral.detail or f"{_definition.name} failed")
                if tool_context.loop_guard is not None:
                    if effect_key is not None and not tool_context.loop_guard.observe_effect(
                        effect_key, result=projected, operation=receipt,
                    ):
                        raise AgentOutcomeUnknown(operation_id or tool_call_id, "无法核对外部操作回执。")
                    tool_context.loop_guard.observe_result(
                        projected,
                        tool_name=_definition.name,
                        read_only=_definition.access == "read",
                        raw_args=raw_args,
                    )
                if serialized_size(projected) > _definition.max_result_chars:
                    offloaded = _offloaded_tool_result(
                        projected,
                        tool_context=tool_context,
                        definition=_definition,
                        tool_call_id=tool_call_id,
                    )
                    return (
                        offloaded
                        if offloaded is not None
                        else payload_too_large(_definition.max_result_chars)
                    )
                return _bounded(projected, _definition.max_result_chars)
            # Reports return structured failures without throwing. A failed
            # generation can still leave an audit row, never a completed report.
            failed_report = journal_report and isinstance(result, Mapping) and result.get("status") == "failed"
            if journal is not None and operation_id:
                if not lease_is_valid():
                    raise ToolRejected("approved operation lease is no longer active")
                preview = approval_preview
                expected_after_hash = preview.get("after_hash")
                actual_after_hash = result.get("after_hash") if isinstance(result, Mapping) else None
                if expected_after_hash is not None and actual_after_hash != expected_after_hash:
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown",
                        result=_operation_result(result),
                        error={"code": "after_hash_mismatch"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "outcome_unknown"
                    if versioned:
                        raise AgentOutcomeUnknown(operation_id, "写入结果与已批准的预览不符，请先核对目标版本。")
                    raise ToolRejected("approved operation result does not match the preview")
                if versioned and _definition.name == "run_story_narrative":
                    status = narrative_execution_status(
                        result, project_id=tool_context.project_id, run_id=args.run_id,
                        job_id=approval_preview.get("job_id"),
                    )
                    journal_result = narrative_journal_result(result)
                    if status != "succeeded":
                        operation_status = "outcome_unknown" if status == "outcome_unknown" else "failed"
                        operation = journal.update_operation(
                            operation_id, status=operation_status, result=_operation_result(journal_result),
                            error={"code": "narrative_" + status},
                            expected_statuses=("running",), **lease_kwargs(),
                        )
                        if status == "outcome_unknown":
                            raise AgentOutcomeUnknown(operation_id, "叙事任务尚无确定结果，请先核对作业状态。")
                        if tool_context.loop_guard is not None:
                            tool_context.loop_guard.failed_attempt(effect_key)
                            tool_context.loop_guard.record_progress(operation)
                        raise NarrativeExecutionStopped(f"叙事任务未完成（{status}），本轮后续操作已停止。")
                else:
                    journal_result = result
                if failed_report:
                    journal.update_operation(
                        operation_id, status="failed", result=_operation_result(result),
                        error={"code": result.get("error_code") or "report_failed"},
                        expected_statuses=("running",), **lease_kwargs(),
                    )
                    operation_status = "failed"
                elif journal_report and not (
                    isinstance(result, Mapping)
                    and result.get("chapter_id") == tool_context.approval_baseline.get("target_id")
                    and has_domain_receipt(_definition.name, raw_args, result)
                ):
                    journal.update_operation(
                        operation_id, status="outcome_unknown", error={"code": "missing_report_receipt"},
                        expected_statuses=("running",), **lease_kwargs(),
                    )
                    operation_status = "outcome_unknown"
                    raise AgentOutcomeUnknown(operation_id, "报告回执缺失，不能确认执行结果。")
                elif isinstance(result, Mapping) and result.get("timed_out"):
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown",
                        result=_operation_result(result),
                        error={"code": "command_timeout"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "outcome_unknown"
                else:
                    receipt = journal.update_operation(
                        operation_id,
                        status="applied",
                        result=_operation_result(journal_result),
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "applied"
                    if tool_context.loop_guard is not None and effect_key is None:
                        tool_context.loop_guard.mark_server_verification()
            if tool_context.loop_guard is not None:
                if effect_key is not None:
                    if failed_report or (
                        _definition.name == "propose_canon_from_settlement"
                        and isinstance(result, Mapping) and result.get("status") in {"unmatched", "failed"}
                    ):
                        tool_context.loop_guard.failed_attempt(effect_key)
                    elif not tool_context.loop_guard.observe_effect(
                        effect_key, result=result, operation=receipt, raw_args=None if needs_journal else raw_args,
                    ):
                        raise AgentOutcomeUnknown(operation_id or tool_call_id, "操作回执缺失或与目标不符，请先核对结果。")
                tool_context.loop_guard.observe_result(
                    result,
                    tool_name=_definition.name,
                    read_only=_definition.access == "read",
                    raw_args=raw_args,
                )
            if (
                _definition.name == "request_tool_capabilities"
                and isinstance(result, Mapping)
                and isinstance(result.get("groups"), (list, tuple))
            ):
                return DiscoveryResult(result, _definition.max_result_chars)
            if serialized_size(result) > _definition.max_result_chars:
                offloaded = _offloaded_tool_result(
                    result, tool_context=tool_context, definition=_definition, tool_call_id=tool_call_id
                )
                return offloaded if offloaded is not None else payload_too_large(_definition.max_result_chars)
            return _bounded(result, _definition.max_result_chars)
        except (AgentLoopCircuitOpen, NarrativeExecutionStopped):
            # This is a harness-level stop signal, not a recoverable
            # tool failure.  Let the service finalize the run with a
            # dedicated code instead of giving the model another retry.
            raise
        except AgentOutcomeUnknown as unknown:
            if versioned and tool_context.loop_guard is not None:
                tool_context.loop_guard.unresolved_operation = unknown.operation_id or _definition.name
            # 中立 unknown 已经写进账本（outcome_unknown）。它是整停信号，不是可重试的工具失败，
            # 不许被下面的通用失败转换折成 ToolRejected。
            raise
        except ToolOutcome as exc:
            if tool_context.loop_guard is not None:
                tool_context.loop_guard.failed_attempt(effect_key)
            if (
                tool_context.loop_guard is not None
                and str(exc).startswith("blueprint_stale:")
            ):
                tool_context.loop_guard.reset_read_state_sequence()
            if journal is not None and operation_id and operation_status is None and lease_is_valid():
                stale = _definition.name in ({"write_file", "apply_patch", "manage_skill", "install_attached_skill_archive", "write_chapter"} | _VERSION_BOUND_TOOLS) and any(
                    marker in str(exc).lower()
                    for marker in ("hash", "changed", "preview", "target was not found", "revision", "fingerprint", "approval_stale", "candidate_stale", "proposal_stale")
                )
                stale_job = _definition.name == "run_story_narrative" and str(exc).startswith("approval_stale:")
                if stale or stale_job:
                    reason = str(exc) if stale_job else "approved preview is stale; file hash changed; reapproval required"
                    journal.update_operation(
                        operation_id,
                        status="stale",
                        error={"code": "approval_stale", "message": "approved preview is stale"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    if hasattr(journal, "mark_interaction_stale"):
                        try:
                            journal.mark_interaction_stale(
                                turn_id=tool_context.turn_id,
                                tool_call_id=tool_call_id,
                                reason=reason,
                            )
                        except (KeyError, AgentConflict):
                            # Direct registry unit tests may not have an
                            # interaction row; the operation journal is
                            # still the authoritative stale fact.
                            pass
                    if stale_job:
                        raise
                    raise ToolRejected(f"approval_stale: {reason}") from exc
                else:
                    outcome_unknown = "outcome unknown" in str(exc).lower()
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown" if _definition.name == "run_bash" or outcome_unknown else "failed",
                        error={"code": "outcome_unknown" if outcome_unknown else "tool_execution_failed"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
            raise
        except Exception as exc:
            if tool_context.loop_guard is not None:
                tool_context.loop_guard.failed_attempt(effect_key)
            if journal is not None and operation_id and operation_status is None and lease_is_valid():
                stale = _definition.name in ({"write_file", "apply_patch", "manage_skill", "install_attached_skill_archive", "write_chapter"} | _VERSION_BOUND_TOOLS) and any(
                    marker in str(exc).lower()
                    for marker in ("hash", "changed", "preview", "target was not found", "revision", "fingerprint", "approval_stale", "candidate_stale", "proposal_stale")
                )
                if stale:
                    journal.update_operation(
                        operation_id,
                        status="stale",
                        error={"code": "approval_stale", "message": "approved preview is stale"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    if hasattr(journal, "mark_interaction_stale"):
                        try:
                            journal.mark_interaction_stale(
                                turn_id=tool_context.turn_id,
                                tool_call_id=tool_call_id,
                                reason="approved preview is stale; file hash changed; reapproval required",
                            )
                        except (KeyError, AgentConflict):
                            pass
                    raise ToolRejected(
                        "approval_stale: approved preview is stale; file hash changed; reapproval required"
                    ) from exc
                else:
                    outcome_unknown = "outcome unknown" in str(exc).lower()
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown" if _definition.name == "run_bash" or outcome_unknown else "failed",
                        error={"code": "outcome_unknown" if outcome_unknown else "tool_execution_failed"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
            # Convert adapter failures into a structured terminal tool
            # result so the model can recover and the public stream can
            # truthfully show a failed tool call.  Preserve only the
            # stable domain code and message; never include secrets or
            # raw provider payloads in the tool result.
            raise ToolRejected(_tool_failure_message(exc)) from exc

    def visible_definitions(self, context: AgentToolContext | None = None) -> list[ToolDefinition]:
        """这个会话此刻能给模型用的工具声明，形状与任何引擎无关。

        「模型能看见哪些工具」只有这一处判定：`model_visible` 决定默认露面，`run_bash` 在
        full 模式下由授权结果临时解禁。`agent_runtime.tools.core_tools`、checkpoint 与
        扩展面读的都是这一格 —— 判定一旦有两份，「工具在时间线上出现过却没被授权」这类
        两边各自成立、合起来漏权的形状就没有人负责了。
        """

        allowed_names = getattr(context, "allowed_tool_names", None) if context is not None else None
        from .story_creation_guidance import workflow_allows_tool
        visible: list[ToolDefinition] = []
        for definition in self._definitions.values():
            if allowed_names is not None and definition.name not in allowed_names:
                continue
            if context is not None and not workflow_allows_tool(context.context_snapshot, definition):
                continue
            if (definition.name == "stage_blueprint_proposal" and context is not None
                    and context.context_snapshot.get("_book_settings")):
                from .agent_tool_schemas import StageBookSettingsArgs
                definition = replace(definition, args_model=StageBookSettingsArgs, description=(
                    "仅暂存一份全书设定提案供作者审阅。先读 read_blueprint(book)，回传 target 三项指纹。"
                    "content 只写选定范围内的变化，其余内容由服务端保留。"
                ))
            if definition.name == "creative_workflow" and context is not None:
                from .agent_plot_flow import active_plot_workflow
                from .story_creation_guidance import can_use_workflow
                if not (can_use_workflow(context.context_snapshot) or active_plot_workflow(context.context_snapshot)):
                    continue
                from .story_creation_guidance import workflow_definition
                definition = workflow_definition(context.context_snapshot, definition)
            if definition.name == "suggest_creation_step" and context is not None:
                from .story_creation_guidance import can_suggest
                if not can_suggest(context.context_snapshot):
                    continue
            authorization = decide_tool_authorization(
                definition,
                normalize_authorization_mode(getattr(context, "authorization_mode", "auto")),
            ) if context is not None else None
            command_enabled_by_full_access = (
                definition.name == "run_bash"
                and context is not None
                and authorization is not None
                and authorization.mode == "full"
                and authorization.allowed
            )
            if not definition.model_visible and not command_enabled_by_full_access:
                continue
            visible.append(definition)
        return visible


def _preview_reviewed_action(ctx: AgentToolContext, args: BaseModel) -> Mapping[str, Any]:
    """Build a concrete, server-owned preview for approved domain actions."""

    if ctx.context_snapshot.get("_book_settings"):
        from .agent_tool_schemas import StageBlueprintProposalArgs
        if isinstance(args, StageBlueprintProposalArgs):
            from .agent_tool_blueprints import preview_selected_book
            return preview_selected_book(ctx, args)
    data = args.model_dump(exclude_none=True)
    action = str(data.get("action") or "").strip().lower()

    resource_getter: tuple[str, Callable[[str], Mapping[str, Any] | None]] | None = None
    if isinstance(args, StageEntityChangeArgs):
        resource_getter = ("entity", ctx.store.get_entity)
        reserved = {"action", "entity_id", "expected_revision_id", "expected_updated_at", "commit_message"}
    elif isinstance(args, StageRelationshipChangeArgs):
        resource_getter = ("relationship", ctx.store.get_relationship)
        reserved = {"action", "relationship_id", "expected_revision_id", "commit_message"}
    elif isinstance(args, StageFactChangeArgs):
        resource_getter = ("fact", ctx.store.get_fact)
        reserved = {"action", "fact_id", "expected_revision_id", "commit_message"}
    elif isinstance(args, StageMaterialChangeArgs):
        resource_getter = ("entity", ctx.store.get_entity)
        reserved = {"entity_id", "source_revision", "reason"}
    elif isinstance(args, StageThreadChangeArgs):
        resource_getter = ("thread", ctx.store.get_thread)
        reserved = {"action", "thread_id", "expected_revision_id", "commit_message"}
    elif isinstance(args, StageChapterChangeArgs):
        resource_getter = ("chapter", ctx.store.get_chapter)
        reserved = {"action", "chapter_id", "expected_revision_id", "expected_updated_at", "commit_message"}
    else:
        reserved = set()

    if resource_getter is not None:
        resource_name, getter = resource_getter
        resource_id = next(
            (
                data.get(key)
                for key in (
                    "entity_id",
                    "relationship_id",
                    "fact_id",
                    "thread_id",
                    "chapter_id",
                )
                if data.get(key)
            ),
            None,
        )
        current_resource = getter(str(resource_id)) if resource_id else None
        current = dict(current_resource) if current_resource else {}
        changes = {key: value for key, value in data.items() if key not in reserved}
        normalized_after: Mapping[str, Any] | None = None
        if action != "delete":
            if isinstance(args, StageRelationshipChangeArgs):
                normalized_after = _relationship_values(current or None, args)
                if normalized_after.get("relation_type"):
                    normalized_after = {
                        **normalized_after,
                        "relation_type": ctx.store.resolve_relation_type(normalized_after["relation_type"])[0],
                    }
            elif isinstance(args, StageFactChangeArgs):
                normalized_after = _fact_values(current or None, args)
            elif isinstance(args, StageThreadChangeArgs):
                normalized_after = _thread_change_values(current or None, args)
            elif isinstance(args, StageChapterChangeArgs):
                normalized_after = _chapter_change_values(ctx, current or None, args)
            elif isinstance(args, StageMaterialChangeArgs):
                entity_kind = str(current.get("kind") or "").strip().lower() or None
                normalized_after = bounded_material_changes(args.changes, entity_kind=entity_kind)
                extension_values = normalized_after.pop("extension_values", None)
                if extension_values:
                    normalized_after = {
                        **dict(normalized_after),
                        "extension_properties": _preview_material_extension_values(
                            ctx, str(resource_id), extension_values
                        ),
                    }
        if action == "create":
            before: Mapping[str, Any] = {}
            if isinstance(args, StageEntityChangeArgs):
                after = {
                    "kind": str(args.kind or "").strip().lower(),
                    "name": str(args.name or "").strip(),
                    "summary": str(args.summary or "").strip(),
                    "aliases": list(args.aliases or []),
                    "status": args.status or "active",
                    "metadata": dict(args.metadata or {}),
                    **({"profile": dict(args.profile)} if args.profile is not None else {}),
                }
            elif normalized_after is not None:
                after = normalized_after
            else:
                after = changes
            changed_fields = sorted(after)
        elif action in {"delete", "archive"}:
            before = current
            after = {} if action == "delete" else (normalized_after or changes)
            changed_fields = sorted(
                key for key in (set(before) if action == "delete" else set(after))
                if before.get(key) != after.get(key)
            )
        else:
            before = current
            after = normalized_after if normalized_after is not None else changes
            comparison = normalized_after if normalized_after is not None else changes
            changed_fields = sorted(key for key, value in comparison.items() if before.get(key) != value)
        target = str(resource_id or changes.get("name") or changes.get("title") or resource_name)
        operation = f"{resource_name}_{action or 'change'}"
        staged_only = isinstance(
            args,
            (
                StageEntityChangeArgs,
                StageRelationshipChangeArgs,
                StageFactChangeArgs,
                StageMaterialChangeArgs,
                StageThreadChangeArgs,
            ),
        )
        source_preview = None
        approval_baseline: dict[str, Any] = {
            "target_id": str(resource_id or "") or None,
            "record_type": resource_name,
            "record_revision": str(current.get("revision_id") or "") or None,
            "record_updated_at": str(current.get("updated_at") or "") or None,
        }
        if resource_name in {"entity", "relationship", "fact", "thread"}:
            record_preview = preview_record_change(
                ctx.store,
                ctx.notes_root,
                {
                    "kind": f"{resource_name}_{action or 'update'}",
                    "payload": data,
                },
                operation_id=ctx.operation_id,
            )
            source_preview = record_preview.get("source")
            approval_baseline = dict(record_preview.get("approval_baseline") or approval_baseline)
        elif resource_name == "chapter" and current:
            note_path = str(current.get("note_path") or "")
            chapter_content = get_note_content(str(ctx.notes_root), note_path) if ctx.notes_root and note_path else None
            approval_baseline.update(
                {
                    "chapter_revision_id": str(current.get("current_revision_id") or "") or None,
                    "file_fingerprint": content_fingerprint(chapter_content) if chapter_content is not None else None,
                    "source_fingerprint": content_fingerprint(chapter_content) if chapter_content is not None else None,
                    "note_path": note_path,
                }
            )
        preview = {
            "operation": operation,
            "summary": (
                "故事正典保持不变；审批后仅保存一条待作者单独采纳的资料提案。"
                if staged_only
                else f"{resource_name} {action or 'change'}：审批后写入项目正典并记录 Story Commit"
            ),
            "target": target,
            "risk": "medium",
            "before": bounded_value(before, 8_000),
            "after": bounded_value(after, 8_000),
            "changed_fields": changed_fields,
            "before_hash": _tool_args_hash(before),
            "request": bounded_value(data, 4_000),
            "reversible": True,
            "project_id": ctx.project_id,
            "staged_only": staged_only,
            "source": source_preview,
            "approval_baseline": approval_baseline,
        }
        # These typed material operations stage a review record; they do not
        # claim to have written the proposed `after` value into canon. The
        # gateway therefore verifies argument/idempotency facts, not a hash of
        # a canonical write that has not happened.
        if not staged_only:
            preview["after_hash"] = _tool_args_hash(after)
        return preview
    if isinstance(args, StageSemanticRefactorArgs):
        chapter = ctx.store.get_chapter(args.chapter_id)
        content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) if chapter else ""
        preview = preview_refactor(
            ctx.store,
            args.chapter_id,
            content or "",
            entity_id=args.entity_id,
            replacement=args.replacement,
        )
        before = {
            "chapter_id": args.chapter_id,
            "revision_id": chapter.get("current_revision_id") if chapter else None,
            "input_fingerprint": preview["input_fingerprint"],
        }
        chapter_content = content or ""
        approval_baseline = {
            "target_id": args.chapter_id,
            "record_type": "chapter",
            "record_revision": str((chapter or {}).get("current_revision_id") or "") or None,
            "chapter_revision_id": str((chapter or {}).get("current_revision_id") or "") or None,
            "record_updated_at": str((chapter or {}).get("updated_at") or "") or None,
            "file_fingerprint": content_fingerprint(chapter_content),
            "source_fingerprint": content_fingerprint(chapter_content),
            "semantic_input_fingerprint": str(preview.get("input_fingerprint") or ""),
            "note_path": str((chapter or {}).get("note_path") or ""),
        }
        after = {"replacement": args.replacement, "changes": preview["changes"]}
        return {
            "operation": "semantic_refactor",
            "summary": "替换章节中的实体引用；审批后写入新的章节修订并记录 Story Commit",
            "target": args.chapter_id,
            "risk": "medium",
            "before": before,
            "after": bounded_value(after, 8_000),
            "changed_fields": ["chapter_content"],
            "change_count": len(preview["changes"]),
            "request": bounded_value(data, 4_000),
            "reversible": True,
            "project_id": ctx.project_id,
            "approval_baseline": approval_baseline,
        }

    target = next(
        (
            data.get(key)
            for key in (
                "chapter_id",
                "entity_id",
                "relationship_id",
                "fact_id",
                "thread_id",
                "card_set_id",
                "run_id",
                "artifact_id",
            )
            if data.get(key)
        ),
        "story-project",
    )
    return {
        "operation": "storyide_domain_action",
        "summary": "执行一项经过作者审批的 Yanxu Story 项目操作",
        "target": str(target),
        "risk": "medium",
        "request": bounded_value(data, 4_000),
        "reversible": True,
        "project_id": ctx.project_id,
    }


def _preview_direct_story_write(ctx: AgentToolContext, args: BaseModel) -> Mapping[str, Any]:
    """Show the same version-bound diff while accurately describing a direct canon write."""

    preview = dict(_preview_reviewed_action(ctx, args))
    preview.update(
        {
            "summary": "授权后直接写入故事正典，并记录 Story Commit。",
            "staged_only": False,
            "canonical": True,
            "story_commit": True,
        }
    )
    # The handler first creates an internal proposal and commits it through ReviewService;
    # its canonical after hash is produced by that transaction, not the proposal-stage preview.
    preview.pop("after_hash", None)
    return preview




def _preview_write_file(ctx: AgentToolContext, args: WriteFileArgs) -> Mapping[str, Any]:
    return _preview_write_file_impl(ctx, args, sha256_text=_sha256_text, diff_preview=_diff_preview)


def _chapter_draft_store(ctx: AgentToolContext) -> Any:
    store = ctx.agent_store or getattr(ctx.store, "_agent_store_instance", None)
    if store is None or str(getattr(store, "project_id", "")) != ctx.project_id:
        raise StoryStateError("chapter draft storage is unavailable for this project")
    return store


def _chapter_write_content(
    ctx: AgentToolContext,
    args: WriteChapterArgs,
    chapter: Mapping[str, Any],
) -> tuple[str, Mapping[str, Any] | None]:
    """Resolve either a bounded inline body or one immutable staged draft."""

    if args.draft_id:
        draft = _get_ready_chapter_draft(
            _chapter_draft_store(ctx),
            project_id=ctx.project_id,
            session_id=ctx.session_id,
            draft_id=args.draft_id,
        )
        if str(draft["chapter_id"]) != args.chapter_id:
            raise StoryStateError("chapter draft is bound to a different chapter")
        if args.expected_revision_id and args.expected_revision_id != draft["expected_revision_id"]:
            raise StoryStateError("chapter draft revision differs from the requested revision")
        current_revision_id = str(chapter.get("current_revision_id") or "")
        current = str(chapter.get("content") or "")
        if (
            current_revision_id != str(draft["expected_revision_id"])
            or content_fingerprint(current) != str(draft["base_content_fingerprint"])
        ):
            try:
                _mark_chapter_draft_stale(
                    _chapter_draft_store(ctx),
                    project_id=ctx.project_id,
                    session_id=ctx.session_id,
                    draft_id=args.draft_id,
                )
            except Exception:
                logger.warning("Failed to mark stale chapter draft", exc_info=True)
            raise StoryStateError("chapter changed after the draft was finalized; stage a new draft")

        baseline = ctx.approval_baseline
        if ctx.operation_id and (
            str(baseline.get("chapter_draft_id") or "") != args.draft_id
            or str(baseline.get("chapter_draft_sha256") or "") != str(draft["content_sha256"])
            or int(baseline.get("chapter_draft_segments") or 0) != int(draft["segment_count"])
            or int(baseline.get("chapter_draft_chars") or 0) != int(draft["content_chars"])
        ):
            raise ToolRejected("approval_stale: finalized chapter draft differs from the approved preview")
        return str(draft["content"]), draft
    if args.content is None:
        raise StoryStateError("write_chapter requires inline content or a finalized draft")
    return args.content, None


def _preview_write_chapter(ctx: AgentToolContext, args: WriteChapterArgs) -> Mapping[str, Any]:
    adapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store)
    chapter = adapter.get(args.chapter_id, include_content=True)
    if chapter is None:
        raise StoryStateError("chapter not found")
    current_revision_id = str(chapter.get("current_revision_id") or "")
    if args.expected_revision_id and args.expected_revision_id != current_revision_id:
        raise StoryStateError("chapter revision changed since it was read")
    content, draft = _chapter_write_content(ctx, args, chapter)
    current = str(chapter.get("content") or "")
    fingerprint = content_fingerprint(current)
    current_status = str(chapter.get("status") or "planned")
    next_status = current_status if current_status == "archived" else "completed"
    title = str(chapter.get("title") or args.chapter_id)
    summary = f"将完整内容写入正典章节「{title}」"
    if draft is not None:
        summary += (
            f"（由 {draft['segment_count']} 段草稿汇总，共 {draft['content_chars']} 字；"
            "确认绑定汇总后的完整正文，差异预览有长度上限）"
        )
    summary += "，并保持归档状态" if next_status == "archived" else "，并将章节状态标记为已完成"
    summary += "、记录 Story Commit"
    approval_baseline = {
        "target_id": args.chapter_id,
        "record_type": "chapter",
        "record_revision": current_revision_id,
        "chapter_revision_id": current_revision_id,
        "record_updated_at": str(chapter.get("updated_at") or "") or None,
        "file_fingerprint": fingerprint,
        "source_fingerprint": fingerprint,
        "note_path": str(chapter.get("note_path") or ""),
    }
    if draft is not None:
        approval_baseline.update(
            {
                "chapter_draft_id": str(draft["draft_id"]),
                "chapter_draft_sha256": str(draft["content_sha256"]),
                "chapter_draft_segments": int(draft["segment_count"]),
                "chapter_draft_chars": int(draft["content_chars"]),
                "chapter_draft_base_fingerprint": str(draft["base_content_fingerprint"]),
            }
        )
    return {
        "operation": "write_chapter",
        "summary": summary,
        "target": str(chapter.get("note_path") or args.chapter_id),
        "chapter_id": args.chapter_id,
        "chapter_title": str(chapter.get("title") or ""),
        "chapter_status": {"before": current_status, "after": next_status},
        "expected_revision_id": current_revision_id,
        "risk": "medium",
        "canonical": True,
        "story_commit": True,
        "before_hash": _sha256_text(current),
        "after_hash": _sha256_text(content),
        "diff": _diff_preview(
            current,
            content,
            str(chapter.get("note_path") or args.chapter_id),
            limit=9_000 if draft is not None else 12_000,
        ),
        "approval_baseline": approval_baseline,
        "reversible": True,
    }


def _preview_apply_patch(ctx: AgentToolContext, args: ApplyPatchArgs) -> Mapping[str, Any]:
    return _preview_apply_patch_impl(ctx, args, sha256_text=_sha256_text, diff_preview=_diff_preview)




def _preview_stage_story_change(ctx: AgentToolContext, args: StageStoryChangeArgs) -> Mapping[str, Any]:
    del ctx
    return {
        "operation": "stage_story_change",
        "summary": f"生成 {args.kind} 候选提案",
        "target": args.kind,
        "risk": "medium",
        "diff": "该操作只创建候选提案，不直接修改正典。",
        "reversible": True,
    }





















async def _list_directory(ctx: AgentToolContext, args: ListDirectoryArgs) -> dict[str, Any]:
    return await _list_directory_impl(ctx, args, chapter_verdict=_chapter_verdict)


async def _read_file(ctx: AgentToolContext, args: ReadFileArgs) -> dict[str, Any]:
    return await _read_file_impl(ctx, args, chapter_verdict=_chapter_verdict)


async def _read_document(ctx: AgentToolContext, args: ReadDocumentArgs) -> dict[str, Any]:
    return await _read_document_impl(ctx, args, chapter_verdict=_chapter_verdict)


async def _search_files(ctx: AgentToolContext, args: SearchFilesArgs) -> dict[str, Any]:
    return await _search_files_impl(ctx, args, chapter_verdict=_chapter_verdict)


async def _write_file(ctx: AgentToolContext, args: WriteFileArgs) -> dict[str, Any]:
    return await _write_file_impl(ctx, args, sha256_text=_sha256_text, tool_args_hash=_tool_args_hash)


async def _stage_chapter_draft_segment(
    ctx: AgentToolContext,
    args: StageChapterDraftSegmentArgs,
) -> dict[str, Any]:
    chapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store).get(
        args.chapter_id,
        include_content=True,
    )
    if chapter is None:
        raise StoryStateError("chapter not found")
    current = str(chapter.get("content") or "")
    draft_store = _chapter_draft_store(ctx)
    # 普通新会话没有跨会话写作任务归属。
    writing_task_id = ""
    staged = _stage_chapter_draft_segment_store(
        draft_store,
        project_id=ctx.project_id,
        session_id=ctx.session_id,
        draft_id=args.draft_id,
        chapter_id=args.chapter_id,
        segment_index=args.segment_index,
        content=args.content,
        current_revision_id=str(chapter.get("current_revision_id") or ""),
        base_content_fingerprint=content_fingerprint(current),
        expected_revision_id=args.expected_revision_id,
        # 这一步的出处：业务游标（第几段）与 run 游标（哪一跑做的）是同一件事的两种视图。
        turn_id=ctx.turn_id,
        attempt_id=ctx.attempt_id,
        operation_id=str(getattr(ctx, "operation_id", "") or ""),
        writing_task_id=writing_task_id,
        allow_cross_session=bool(writing_task_id),
    )
    return {
        "project_id": ctx.project_id,
        "status": staged["status"],
        "draft_id": staged["draft_id"],
        "chapter_id": staged["chapter_id"],
        "segment_index": staged["segment_index"],
        "segment_count": staged["segment_count"],
        "content_chars": staged["content_chars"],
        "idempotent_retry": staged["idempotent_retry"],
        "message": "章节片段已暂存为会话草稿，未写入正典；全部分段后调用 finalize_chapter_draft。",
    }


async def _finalize_chapter_draft(
    ctx: AgentToolContext,
    args: FinalizeChapterDraftArgs,
) -> dict[str, Any]:
    draft = _finalize_chapter_draft_store(
        _chapter_draft_store(ctx),
        project_id=ctx.project_id,
        session_id=ctx.session_id,
        draft_id=args.draft_id,
        expected_segment_count=args.expected_segment_count,
    )
    chapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store).get(
        str(draft["chapter_id"]),
        include_content=True,
    )
    if chapter is None:
        _mark_chapter_draft_stale(
            _chapter_draft_store(ctx),
            project_id=ctx.project_id,
            session_id=ctx.session_id,
            draft_id=args.draft_id,
        )
        raise StoryStateError("chapter no longer exists; finalized draft was marked stale")
    current = str(chapter.get("content") or "")
    if (
        str(chapter.get("current_revision_id") or "") != str(draft["expected_revision_id"])
        or content_fingerprint(current) != str(draft["base_content_fingerprint"])
    ):
        _mark_chapter_draft_stale(
            _chapter_draft_store(ctx),
            project_id=ctx.project_id,
            session_id=ctx.session_id,
            draft_id=args.draft_id,
        )
        raise StoryStateError("chapter changed while the draft was being written; start a new draft")
    content = str(draft["content"])
    preview_excerpt = (
        content
        if len(content) <= 1_200
        else content[:600] + "\n…中间内容收起…\n" + content[-600:]
    )
    return {
        "project_id": ctx.project_id,
        "status": "ready",
        "draft_id": draft["draft_id"],
        "chapter_id": draft["chapter_id"],
        "chapter_title": str(chapter.get("title") or ""),
        "segment_count": draft["segment_count"],
        "content_chars": draft["content_chars"],
        "content_sha256": draft["content_sha256"],
        "preview_excerpt": preview_excerpt,
        "message": (
            "所有片段已按序校验并汇总为不可变章节草稿，正文仍未写入正典。"
            "下一步调用 write_chapter，传入相同 chapter_id 与 draft_id；作者确认绑定汇总正文的版本差异预览后才会写入。"
        ),
    }


async def _write_chapter(ctx: AgentToolContext, args: WriteChapterArgs) -> dict[str, Any]:
    adapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store)
    chapter = adapter.get(args.chapter_id, include_content=True)
    if chapter is None:
        raise StoryStateError("chapter not found")
    content, draft = _chapter_write_content(ctx, args, chapter)
    old_content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or ""))
    expected_content_fingerprint = str(ctx.approval_baseline.get("file_fingerprint") or "")
    if not expected_content_fingerprint:
        raise ToolRejected("approval_stale: approved preview has no file fingerprint; reapproval required")
    if draft is not None and (
        str(ctx.approval_baseline.get("chapter_draft_id") or "") != str(draft["draft_id"])
        or str(ctx.approval_baseline.get("chapter_draft_sha256") or "") != str(draft["content_sha256"])
        or str(ctx.approval_baseline.get("chapter_draft_base_fingerprint") or "")
        != str(draft["base_content_fingerprint"])
    ):
        raise ToolRejected("approval_stale: finalized chapter draft differs from the approved preview")
    if draft is None and ctx.approval_baseline.get("chapter_draft_id"):
        raise ToolRejected("approval_stale: approved chapter draft reference is missing")
    operation_id = ctx.operation_id or f"agent-chapter-{uuid.uuid4().hex}"
    message = str(args.author_message or f"Agent 写入 {chapter.get('title') or '章节'}").strip()
    message = f"{message} [agent-operation:{operation_id}]"
    expected_revision_id = (
        str(args.expected_revision_id or ctx.approval_baseline.get("chapter_revision_id") or "") or None
    )
    operation_args_hash = _tool_args_hash(
        {
            "tool": "write_chapter",
            "chapter_id": args.chapter_id,
            "content": content,
            "expected_revision_id": expected_revision_id,
            "expected_content_fingerprint": expected_content_fingerprint,
            "author_message": args.author_message,
            "draft_id": str(draft["draft_id"]) if draft is not None else None,
            "draft_content_sha256": str(draft["content_sha256"]) if draft is not None else None,
        }
    )

    def create_story_commit(_updated: Mapping[str, Any]) -> dict[str, Any]:
        return ctx.store.create_commit(message=message, author="author via Agent")

    updated = adapter.update(
        args.chapter_id,
        expected_revision_id=expected_revision_id,
        expected_updated_at=str(ctx.approval_baseline.get("record_updated_at") or "") or None,
        expected_content_fingerprint=expected_content_fingerprint,
        content=content,
        content_supplied=True,
        author="author via Agent",
        operation_id=operation_id,
        operation_args_hash=operation_args_hash,
        status="completed" if str(chapter.get("status") or "planned") != "archived" else "archived",
        after_update=create_story_commit,
    )
    if updated is None:
        raise StoryStateError("chapter not found")
    from .document_service import DocumentService

    stored_result = DocumentService(ctx.store, ctx.notes_root).documents.operation_result(operation_id) or {}
    commit = stored_result.get("callback_result")
    if not isinstance(commit, Mapping):
        raise StoryStateError("chapter operation did not record its Story Commit result")
    if draft is not None:
        try:
            _mark_chapter_draft_applied(
                _chapter_draft_store(ctx),
                project_id=ctx.project_id,
                session_id=ctx.session_id,
                draft_id=str(draft["draft_id"]),
                operation_id=operation_id,
            )
        except Exception:
            # The canonical operation receipt/Story Commit is already durable.
            # Do not report that committed prose failed because candidate cleanup lagged.
            logger.warning("Chapter committed but its staged draft status did not settle", exc_info=True)
    if ctx.loop_guard is not None:
        # The document operation receipt and its Story Commit are durable
        # server-owned postflight evidence. A second model read would not add
        # confidence after this readback and can trigger an unnecessary loop.
        ctx.loop_guard.mark_server_verification()
    after_hash = str(stored_result.get("content_fingerprint") or _sha256_text(content))
    settlement_status = "skipped"
    try:
        from .story_continuity_service import ChapterSettlementService

        ChapterSettlementService(ctx.store, notes_root=ctx.notes_root).record_pending_settlement(
            args.chapter_id,
            chapter_revision_id=str(updated.get("current_revision_id") or ""),
            content_hash=after_hash,
        )
        settlement_status = "pending"
    except Exception:
        # Post-write settlement marking is best-effort and must never fail a committed write.
        logger.warning("Chapter committed but pending settlement marking failed", exc_info=True)
    base_revision = next(
        (
            revision
            for revision in ctx.store.list_chapter_revisions(args.chapter_id)
            if revision["id"] == expected_revision_id
        ),
        None,
    )
    project_row = ctx.store.get_project() or {}
    cadence_mode = str(project_row.get("drafting_cadence_mode") or "single_polish")
    if cadence_mode == "continuous_draft":
        next_step_hint = (
            "当前为连续草稿模式：建议调用 run_chapter_settlement 刷新本章收尾交接单以承接下一章，"
            "无需展开长篇审稿，可直接继续下一章。"
        )
    else:
        next_step_hint = (
            "当前为逐章精修模式：建议调用 run_chapter_settlement 生成本章收尾交接单；"
            "如有新事实或已收束伏笔，再调用 propose_canon_from_settlement 暂存待审正典提案，"
            "并询问作者是否做接缝/盲读检查或进入下一章。"
        )
    return {
        "project_id": ctx.project_id,
        "status": "committed",
        "chapter": _bounded(updated, 32_000),
        "commit": _bounded(commit, 24_000),
        "operation_id": operation_id,
        "before_hash": str((base_revision or {}).get("content_hash") or _sha256_text(old_content or "")),
        "after_hash": after_hash,
        "settlement_status": settlement_status,
        "drafting_cadence_mode": cadence_mode,
        "next_step_hint": next_step_hint,
        "message": "作者已确认，章节正文已写入正典并记录 Story Commit。",
    }


async def _apply_patch(ctx: AgentToolContext, args: ApplyPatchArgs) -> dict[str, Any]:
    return await _apply_patch_impl(ctx, args, sha256_text=_sha256_text, tool_args_hash=_tool_args_hash)























































































































































































































async def _ask_user_question(_ctx: AgentToolContext, args: AskUserQuestionArgs) -> None:
    """Pause the PydanticAI run so the composer can collect an author answer."""

    raise ToolDeferred(metadata={"question": args.question, "options": list(args.options)})


async def _request_tool_capabilities(
    ctx: AgentToolContext, args: RequestToolCapabilitiesArgs
) -> dict[str, Any]:
    """Queue bounded declarations for the post-batch router; never executes a capability."""
    status_note = (
        "Capability statuses describe only this turn's tool routing and declarations, not provider, model, or network health. "
        "resolution distinguishes available, needs_clarification, needs_approval, deployment_hidden, and not_registered; "
        "unavailable is not evidence that a service is down."
    )
    state = ctx.context_snapshot.get("_tool_routing_runtime_state")
    capability_tools = ctx.context_snapshot.get("_tool_routing_capability_tools")
    candidate_names = set(ctx.context_snapshot.get("_tool_routing_candidate_names") or ())
    registered_names_value = ctx.context_snapshot.get("_tool_routing_registered_names")
    registered_names = set(registered_names_value or ())
    eligible_groups = set(ctx.context_snapshot.get("_tool_routing_eligible_groups") or ())
    capability_policy = ctx.context_snapshot.get("_tool_routing_capability_policy")
    has_resolution_metadata = (
        isinstance(registered_names_value, (list, tuple, set, frozenset))
        and isinstance(capability_policy, Mapping)
    )

    def resolution_for(group: str, names: list[str], status: str) -> str:
        if not has_resolution_metadata:
            return "needs_clarification"
        if not names or not set(names) <= registered_names:
            return "not_registered"
        if not set(names) <= candidate_names:
            return "deployment_hidden"
        if group not in eligible_groups or status == "limit_reached":
            return "needs_clarification"
        policy = capability_policy.get(group)
        if not isinstance(policy, Mapping):
            return "needs_clarification"
        approval_modes = set(policy.get("approval_modes") or ())
        if live_authorization_mode(ctx) in approval_modes:
            return "needs_approval"
        if status in {"already_available", "requested"}:
            return "available"
        return "needs_clarification"

    pending_value = state.get("pending_capability_requests") if isinstance(state, dict) else None
    has_pending_container = pending_value is None or isinstance(pending_value, dict)
    tool_call_id = str(ctx.tool_call_id or "").strip()
    has_identity = bool(tool_call_id and len(tool_call_id) <= 240)
    has_status_metadata = (
        isinstance(state, dict)
        and isinstance(capability_tools, Mapping)
        and has_resolution_metadata
        and isinstance(ctx.context_snapshot.get("_tool_routing_candidate_names"), (list, tuple, set, frozenset))
        and isinstance(ctx.context_snapshot.get("_tool_routing_eligible_groups"), (list, tuple, set, frozenset))
        and has_pending_container
    )
    exposure_version = state.get("exposure_version") if isinstance(state, Mapping) else None
    if exposure_version is None:
        exposure_version = ctx.context_snapshot.get("_tool_routing_exposure_version")

    def approval_requirement_for(group: str) -> str:
        if not has_resolution_metadata:
            return "unknown"
        policy = capability_policy.get(group)
        if not isinstance(policy, Mapping):
            return "unknown"
        approval_modes = set(policy.get("approval_modes") or ())
        return (
            "required_by_mode"
            if live_authorization_mode(ctx) in approval_modes
            else "none_by_mode"
        )

    def group_result(
        group: str,
        status: str,
        names: list[str],
        *,
        declaration_state: str | None = None,
        reason_code: str | None = None,
        next_action: str | None = None,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {
            "capability": group,
            "status": status,
            "resolution": resolution_for(group, names, status),
        }
        if reason_code is None:
            reason_code = "routing_metadata_missing"
        stable_id = (
            stable_capability_request_id(
                project_id=ctx.project_id,
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                tool_call_id=tool_call_id,
                capability=group,
            )
            if has_identity and has_status_metadata
            else None
        )
        row.update(
            status_fields(
                declaration_state=declaration_state or "unknown",
                reason_code=reason_code,
                approval_requirement=approval_requirement_for(group),
                next_action=next_action,
                request_id=stable_id,
                source_tool_call_id=tool_call_id if stable_id else None,
                exposure_version=exposure_version,
            )
        )
        return row

    if not isinstance(state, dict) or not isinstance(capability_tools, Mapping):
        return {
            "groups": [
                group_result(group, "unavailable", [], reason_code="routing_metadata_missing")
                for group in args.groups
            ],
            "note": status_note,
            "next_step": (
                "Tool routing details are unavailable for this turn. Do not repeat capability discovery or infer a provider outage. "
                "Answer from the existing conversation where possible; if no staging tool result returned a proposal ID, state that no proposal was created."
            ),
        }
    calls = int(state.get("discovery_calls") or 0)
    state["discovery_calls"] = calls + 1
    if isinstance(args, ExternalDiscoveryArgs) and args.groups == ["external.find"]:
        # Only frozen aliases and server-issued group IDs leave the process.
        # Remote descriptions and raw binding metadata are never instructions.
        query = args.query.strip().casefold()
        matches = [
            {"group": group, "tool": name}
            for group in sorted(eligible_groups) if group.startswith("external.")
            for name in capability_tools.get(group, ())
            if name in candidate_names and name in registered_names
            and (not query or query in name.casefold() or query in group.casefold())
        ]
        page = matches[args.offset:args.offset + 4]
        end = args.offset + len(page)
        return {
            "matches": page,
            "next_offset": end if end < len(matches) else None,
            "note": "Request the returned group IDs via groups to load their schemas next batch. No action was approved.",
        }
    refusals = state.get("refusals")
    refusals = refusals if isinstance(refusals, dict) else {}
    state["refusals"] = refusals
    capacity = ctx.context_snapshot.get("_tool_routing_capacity")
    capacity = capacity if isinstance(capacity, Mapping) else {}
    declaration_tokens = ctx.context_snapshot.get("_tool_routing_declaration_tokens")
    declaration_tokens = declaration_tokens if isinstance(declaration_tokens, Mapping) else {}
    available_names = set(ctx.available_tool_names or ())
    budget_tokens = capacity.get("max_schema_estimated_tokens")
    used_tokens = capacity.get("schema_estimated_tokens")
    capacity_known = (
        isinstance(budget_tokens, int)
        and not isinstance(budget_tokens, bool)
        and budget_tokens > 0
        and isinstance(used_tokens, int)
        and not isinstance(used_tokens, bool)
        and used_tokens >= 0
    )

    def refused(group: str, names: list[str], row: dict[str, Any]) -> dict[str, Any]:
        """Count one refusal; a repeated identical one gets a terminal action.

        The catalog is finite, so this cannot loop forever - but a model that
        keeps asking for the same unavailable group must be told to stop
        instead of being handed a new state event every batch.
        """

        count = int(refusals.get(group) or 0) + 1
        refusals[group] = count
        if count >= 3:
            return group_result(
                group,
                "unavailable",
                names,
                declaration_state="blocked",
                reason_code="repeated_refusal",
            )
        return group_result(
            group,
            str(row.get("status") or "unavailable"),
            names,
            declaration_state="blocked",
            reason_code=str(row.get("reason_code") or "dependency_unavailable"),
        )

    results: list[dict[str, Any]] = []
    requested: list[str] = []
    # Several discovery calls can execute before the next provider batch.
    # Reserve each queued schema once until the controller settles that batch.
    reserved = {
        group for groups in (pending_value.values() if isinstance(pending_value, dict) else ())
        if isinstance(groups, (list, tuple)) for group in groups if isinstance(group, str)
    }
    queued_tokens = sum(int(declaration_tokens.get(group) or 0) for group in reserved)
    plan = ctx.declaration_plan
    planned = set(available_names)
    if plan is not None:
        for group in sorted(reserved):
            prior = plan.resolve(group, planned)
            if prior is not None:
                planned.update(prior.names)

    for group in args.groups:
        names = [str(name) for name in capability_tools.get(group, ()) if str(name)]
        expansion = plan.resolve(group, planned) if plan is not None and group in eligible_groups else None
        cost = 0 if group in reserved else int(declaration_tokens.get(group) or 0)
        if not has_status_metadata:
            legacy_status = "requested" if names and set(names) <= candidate_names and group in eligible_groups else "unavailable"
            results.append(
                group_result(
                    group,
                    legacy_status,
                    names,
                    declaration_state="unknown",
                    reason_code="routing_metadata_missing",
                    next_action="inspect_status",
                )
            )
        elif not names or not set(names) <= registered_names:
            results.append(refused(group, names, {"status": "unavailable", "reason_code": "not_registered"}))
        elif not set(names) <= candidate_names:
            results.append(
                refused(
                    group,
                    names,
                    {"status": "unavailable", "reason_code": "not_exposed_by_configuration"},
                )
            )
        elif plan is not None and expansion is None:
            results.append(refused(group, names, {"status": "unavailable", "reason_code": "dependency_unavailable"}))
        elif (expansion.names if expansion is not None else set(names)) <= available_names:
            status = "already_available"
            results.append(
                group_result(group, status, names, declaration_state="active", reason_code="already_declared")
            )
        elif capacity_known and (
            not plan.fits(planned | expansion.names, budget_tokens - max(0, used_tokens - plan.tokens(available_names)))
            if plan is not None else used_tokens + queued_tokens + cost > budget_tokens
        ):
            # Capacity is a resource fact: never reported as an author refusal
            # or a provider failure.
            results.append(
                refused(group, names, {"status": "unavailable", "reason_code": "capacity_limit"})
            )
        else:
            status = "requested"
            if has_identity:
                requested.append(group)
                if expansion is not None:
                    planned.update(expansion.names)
                else:
                    queued_tokens += cost
                    reserved.add(group)
                results.append(
                    group_result(
                        group,
                        status,
                        names,
                        declaration_state="queued",
                        reason_code="awaiting_batch_boundary",
                        next_action="wait_batch",
                    )
                )
            else:
                results.append(
                    group_result(
                        group,
                        status,
                        names,
                        declaration_state="unknown",
                        reason_code="routing_metadata_missing",
                        next_action="inspect_status",
                    )
                )
    pending = state.setdefault("pending_capability_requests", {}) if has_pending_container else None
    if isinstance(pending, dict) and has_identity and requested:
        pending[tool_call_id] = requested
    result: dict[str, Any] = {
        "groups": results,
        "note": (
            "Capability statuses and resolutions are independent: one unavailable group does not block another group. "
            "requested means declarations are queued for the next safe batch boundary. "
            + status_note
        ),
    }
    apply_status = next(
        (item["status"] for item in results if item["capability"] == "materials.apply"),
        None,
    )
    write_status = next(
        (item["status"] for item in results if item["capability"] == "materials.write"),
        None,
    )
    capacity_row = next(
        (item for item in results if item.get("reason_code") == "capacity_limit"),
        None,
    )
    if capacity_row is not None:
        blocked = [item["capability"] for item in results if item.get("reason_code") == "capacity_limit"]
        result["next_step"] = (
            "本回合的工具声明容量已到上限（capacity_limit）：这既不是作者不允许，也不是 Provider 或网络故障。"
            f"不要重复申请 {', '.join(blocked)}。"
            "请用当前已声明的工具完成可完成的部分，如实说明哪一部分因声明容量未能完成；"
            f"可另开一轮只处理 {blocked[0]} 对应的一项任务，或改用更大上下文窗口的模型。"
        )
    elif apply_status == "already_available":
        result["next_step"] = (
            "采用工具已在当前回合可用。先用 list_pending_proposals 读取待处理提案的准确 ID，再将作者明确批准的 "
            "ID 传给 apply_story_proposals。materials.propose 不可用只表示不能新建提案，不影响采用已有提案。"
        )
    elif apply_status == "requested":
        result["next_step"] = (
            "采用工具已排入下一安全批次边界。待工具可用后，先用 list_pending_proposals 读取待处理提案的准确 ID，"
            "再将作者明确批准的 ID 传给 apply_story_proposals。materials.propose 不可用只表示不能新建提案，"
            "不影响采用已有提案。"
        )
    elif write_status in {"already_available", "requested"}:
        result["next_step"] = (
            "故事资料直接写入工具已在当前回合可用，或已排入下一安全批次边界。作者明确要求新增、修改或完善时，"
            "使用 write_entity_change、write_relationship_change、write_fact_change、write_material_change 或 "
            "write_thread_change，按当前授权直接写入并报告 Story Commit。只有作者要求提案、候选或待审时才使用 stage_* 工具。"
        )
    else:
        propose_status = next(
            (item["status"] for item in results if item["capability"] == "materials.propose"),
            None,
        )
        if propose_status in {"already_available", "requested"}:
            readiness = (
                "资料提案工具已在当前回合可用。"
                if propose_status == "already_available"
                else "资料提案工具已排入下一安全批次边界，工具声明更新后即可使用。"
            )
            result["next_step"] = (
                readiness
                + "按任务使用 stage_entity_change、stage_relationship_change、stage_material_change 或 "
                "stage_thread_change 暂存待审候选。materials.apply 不可用不影响暂存；"
                "暂存不等于写入正典，采用需作者明确批准，不应要求作者等工具恢复。"
            )
            if apply_status in {"unavailable", "limit_reached"}:
                result["next_step"] += (
                    "materials.apply 当前不可用或已达本轮上限：不要再次申请采用能力；完成提案暂存后，"
                    "向作者报告待审状态并结束本轮。"
                )
        elif propose_status in {"unavailable", "limit_reached"}:
            availability = (
                "materials.propose 在本回合未进入可用工具路由；这只表示本回合没有开放提案声明，不能判断 Provider 或网络故障。"
                if propose_status == "unavailable"
                else "materials.propose 已达到本回合的能力发现上限；这不是 Provider 或网络故障。"
            )
            result["next_step"] = (
                availability
                + "不要再次申请该能力，不要告诉作者等待/重试就会恢复；根据现有对话完成纯文本答复，或明确说明本回合没有创建提案后结束。"
                "只有实际暂存工具返回 proposal_id 才能说提案已创建。若作者后续提出清晰的新写入请求，再由新回合重新判断路由。"
            )
            if apply_status in {"unavailable", "limit_reached"}:
                result["next_step"] += (
                    "materials.apply 也未在本回合开放；不要尝试替代写入工具，也不要声称已采用。"
                )
        elif apply_status in {"unavailable", "limit_reached"}:
            result["next_step"] = (
                "materials.apply 当前不可用或已达本轮上限。不要重复申请，不要尝试其他写入工具，也不要声称已采用。"
                "如果本轮之前的工具结果已返回 proposal_id 且 status=pending，准确报告该提案仍待审并结束本轮；"
                "只有作者后续明确批准后才能进入采用流程。"
            )
    return result
































async def _delegate_child_task(
    tool_context: AgentToolContext,
    args: Any,
    *,
    profile: str,
    unavailable_message: str,
    waiting_message: str,
) -> Any:
    """登记子任务并挂起父任务，结果回来之后再继续。

    它不自己跑孩子：登记由这里做，执行由驱动在自己的执行槽里做（`AgentService.run_pending_child_runs`），
    于是父任务在等待期间**释放掉自己的执行槽**。挂起的载荷里带着 `child_run_id`，父任务恢复时
    据此把孩子的结果接回那一笔调用。
    """

    delegator = getattr(tool_context, "child_delegator", None)
    if delegator is None:
        raise ToolRejected(unavailable_message)
    raw_budget = getattr(args, "budget", None)
    budget = 48.0 if raw_budget is None else float(raw_budget)
    wait = bool(getattr(args, "wait", True))
    if (getattr(tool_context, "context_snapshot", None) or {}).get("_creative_consultation"):
        from .agent_experts import EXPERT_REQUEST_CAP

        if not wait:
            raise ToolRejected("本轮要在同一条回复中汇总专家意见，请等待结果。")
        budget = min(budget, EXPERT_REQUEST_CAP)
    execution_mode = "sync" if wait else "background"
    started = await delegator.start(
        {
            "profile": profile,
            "instruction": str(getattr(args, "instruction", "") or ""),
            "material_refs": tuple(str(item) for item in (getattr(args, "material_refs", None) or ())),
            "tools": tuple(str(item) for item in (getattr(args, "tools", None) or ())),
            "viewer_entity_id": str(getattr(args, "viewer_entity_id", "") or ""),
            "story_position_id": str(getattr(args, "story_position_id", "") or ""),
            "role": str(getattr(args, "role", "") or ""),
            "model_tier": str(getattr(args, "model_tier", "inherit") or "inherit"),
            "custom_agent_id": str(getattr(args, "custom_agent_id", "") or ""),
            "target_scope": str(getattr(args, "target_scope", "") or ""),
            "subagent_type": str(getattr(args, "subagent_type", "") or ""),
            "execution_mode": execution_mode,
            "budget": budget,
            # 这一笔调用的身份与它所在的模型动作批次：委派身份（spawn）要它们才分得开
            # 「同一段文字出现在另一个动作里」。
            "call_id": str(getattr(tool_context, "tool_call_id", "") or ""),
            "model_action_id": str(getattr(tool_context, "model_action_id", "") or ""),
        }
    )
    status = str(started.get("status") or "")
    if status == "refused":
        raise ToolRejected(str(started.get("reason") or "这次委派被服务端拒绝。"))
    child_id = ""
    if tool_context.context_snapshot.get("_intent_policy_version") == 1 and (
        status == "waiting" or (status == "succeeded" and profile == "staged-collaboration")
    ):
        child_id = child_receipt_id(started, parent_turn_id=tool_context.turn_id)
        if not child_id or (status == "waiting" and not started.get("child_run_id")):
            raise AgentOutcomeUnknown(tool_context.tool_call_id or "", "子任务登记缺少可核对的运行编号。")
    if status == "succeeded":
        return {
            "status": "ok",
            **({"child_run_id": child_id} if child_id else {}),
            "findings": str(started.get("findings") or ""),
            "sources": list(started.get("sources") or []),
            "source": dict(started.get("source") or {}),
            "version": dict(started.get("version") or {}),
            # RB03：完成度 / 缺项 / 已读证据 / 额度与终态并列回给父任务。
            "completion": str(started.get("completion") or "unknown"),
            "stop_reason": str(started.get("stop_reason") or ""),
            "checked": list(started.get("checked") or []),
            "unverified": list(started.get("unverified") or []),
            "budget": dict(started.get("budget") or {}),
        }
    if status != "waiting":
        raise ToolRejected(f"委派没有登记成功：{status or '未知状态'}")
    if not wait:
        scheduler = getattr(delegator, "schedule_background_driver", None)
        if callable(scheduler):
            scheduler()
        return {
            "status": "dispatched",
            "execution_mode": "background",
            "child_run_id": str(started.get("child_run_id") or ""),
            "role": str(getattr(args, "role", "") or ""),
            "model_tier": str(getattr(args, "model_tier", "inherit") or "inherit"),
            "target_scope": str(getattr(args, "target_scope", "") or ""),
            "continued_from_child_run_id": "",
            "authorization": dict(started.get("authorization") or {}),
            "budget": dict(started.get("budget") or {}),
            "note": "子代理已在后台启动；完成后系统会自动唤醒本会话并带回结果。你可以继续处理其他工作或结束本轮等待通知。",
        }
    raise ToolDeferred(
        waiting_message,
        metadata={
            "kind": "child_wait",
            "child_run_id": str(started.get("child_run_id") or ""),
            "authorization": dict(started.get("authorization") or {}),
            "budget": dict(started.get("budget") or {}),
        },
    )


async def _delegate_readonly_analysis(tool_context: AgentToolContext, args: Any) -> Any:
    """把一次只读分析委派给子任务（HA05 首版）。"""

    return await _delegate_child_task(
        tool_context,
        args,
        profile="readonly-analysis",
        unavailable_message="子任务委派在当前运行里不可用（这一跑没有配置只读子任务）。",
        waiting_message="子代理任务已经登记，等它回来之后继续。",
    )


async def _delegate_staged_task(tool_context: AgentToolContext, args: Any) -> Any:
    """把一次暂存草案/提案协作任务委派给子代理。"""

    return await _delegate_child_task(
        tool_context,
        args,
        profile="staged-collaboration",
        unavailable_message="协作子代理委派在当前运行里不可用（这一跑没有配置子任务执行器）。",
        waiting_message="协作子代理任务已经登记，等它回来之后继续。",
    )


async def _define_subagent(tool_context: AgentToolContext, args: Any) -> Any:
    """定义会话级可复用的子代理配置（不扩大权限、不写正典、禁止子代理调用）。"""

    snapshot = tool_context.context_snapshot if isinstance(tool_context.context_snapshot, Mapping) else {}
    if snapshot.get("child_run_id") or snapshot.get("_child_artifact_scope"):
        raise ToolRejected("子代理不能定义新的子代理角色（max_depth=1）。")
    agent_store = getattr(tool_context, "agent_store", None)
    if agent_store is None or not hasattr(agent_store, "save_session_subagent_definition"):
        raise ToolRejected("当前运行不支持会话级子代理定义。")
    try:
        saved = agent_store.save_session_subagent_definition(
            str(tool_context.session_id or ""),
            {
                "name": str(getattr(args, "name", "") or ""),
                "description": str(getattr(args, "description", "") or ""),
                "system_prompt": str(getattr(args, "system_prompt", "") or ""),
                "profile": str(getattr(args, "profile", "readonly-analysis") or "readonly-analysis"),
                "model_tier": str(getattr(args, "model_tier", "inherit") or "inherit"),
                "tools": [str(item) for item in (getattr(args, "tools", None) or ())],
            },
        )
    except (KeyError, ValueError) as exc:
        raise ToolRejected(str(exc)) from exc
    total = (
        len(agent_store.list_session_subagent_definitions(str(tool_context.session_id or "")))
        if hasattr(agent_store, "list_session_subagent_definitions")
        else 1
    )
    return {
        "status": "ok",
        "definition": saved,
        "total": total,
    }


async def _continue_child_run(tool_context: AgentToolContext, args: Any) -> Any:
    """受控续跑一条已终态（succeeded/failed）的子任务，复用其 RB01 归档。"""

    delegator = getattr(tool_context, "child_delegator", None)
    if delegator is None or not hasattr(delegator, "continue_from"):
        raise ToolRejected("子任务续跑在当前运行里不可用（这一跑没有配置子任务执行器）。")
    raw_budget = getattr(args, "budget", None)
    budget = 24.0 if raw_budget is None else float(raw_budget)
    wait = bool(getattr(args, "wait", True))
    execution_mode = "sync" if wait else "background"
    started = await delegator.continue_from(
        {
            "child_run_id": str(getattr(args, "child_run_id", "") or ""),
            "staging_restriction": child_staging_restriction(tool_context.context_snapshot),
            "instruction": str(getattr(args, "instruction", "") or ""),
            "budget": budget,
            "model_tier": str(getattr(args, "model_tier", "inherit") or "inherit"),
            "execution_mode": execution_mode,
            "call_id": str(getattr(tool_context, "tool_call_id", "") or ""),
            "model_action_id": str(getattr(tool_context, "model_action_id", "") or ""),
        }
    )
    status = str(started.get("status") or "")
    if status == "refused":
        raise ToolRejected(str(started.get("reason") or "这次子任务续跑被服务端拒绝。"))
    if status == "succeeded":
        return {
            "status": "ok",
            "findings": str(started.get("findings") or ""),
            "sources": list(started.get("sources") or []),
            "source": dict(started.get("source") or {}),
            "version": dict(started.get("version") or {}),
            "completion": str(started.get("completion") or "unknown"),
            "stop_reason": str(started.get("stop_reason") or ""),
            "checked": list(started.get("checked") or []),
            "unverified": list(started.get("unverified") or []),
            "budget": dict(started.get("budget") or {}),
        }
    if status != "waiting":
        raise ToolRejected(f"子任务续跑没有登记成功：{status or '未知状态'}")
    if not wait:
        scheduler = getattr(delegator, "schedule_background_driver", None)
        if callable(scheduler):
            scheduler()
        return {
            "status": "dispatched",
            "execution_mode": "background",
            "child_run_id": str(started.get("child_run_id") or ""),
            "continued_from_child_run_id": str(
                started.get("continued_from_child_run_id") or getattr(args, "child_run_id", "") or ""
            ),
            "authorization": dict(started.get("authorization") or {}),
            "budget": dict(started.get("budget") or {}),
            "note": "续跑子代理已在后台启动；完成后系统会自动唤醒本会话并带回结果。",
        }
    raise ToolDeferred(
        "子任务续跑已经登记，等它回来之后继续。",
        metadata={
            "kind": "child_wait",
            "child_run_id": str(started.get("child_run_id") or ""),
            "authorization": dict(started.get("authorization") or {}),
            "budget": dict(started.get("budget") or {}),
        },
    )


def _ensure_parent_context_for_subagent_control(tool_context: AgentToolContext) -> None:
    snapshot = tool_context.context_snapshot if isinstance(tool_context.context_snapshot, Mapping) else {}
    if snapshot.get("child_run_id") or snapshot.get("_child_artifact_scope"):
        raise ToolRejected("子代理不能管理或给其他子代理发消息（max_depth=1）。")


async def _send_subagent_message(tool_context: AgentToolContext, args: Any) -> Any:
    """向当前会话的子代理发消息：活跃时写入持久化收件箱（实时转向），终态时无缝续跑。"""

    _ensure_parent_context_for_subagent_control(tool_context)
    target_id = str(getattr(args, "child_run_id", "") or "").strip()
    message = str(getattr(args, "message", "") or "").strip()
    wait = bool(getattr(args, "wait", False))
    raw_budget = getattr(args, "budget", None)
    budget = 24.0 if raw_budget is None else float(raw_budget)
    agent_store = getattr(tool_context, "agent_store", None)
    if agent_store is None or not hasattr(agent_store, "get_child_run"):
        raise ToolRejected("当前运行不支持子代理消息通道。")
    row = agent_store.get_child_run(target_id)
    if row is None:
        raise ToolRejected(f"child-run-not-found: 当前项目里找不到子任务 {target_id}")
    parent_turn_id = str(row.get("parent_turn_id") or "")
    parent_turn = agent_store.get_turn(parent_turn_id) if parent_turn_id else None
    if parent_turn is None or str(parent_turn.get("session_id") or "") != str(
        tool_context.session_id or ""
    ):
        raise ToolRejected(f"child-run-not-found: 子任务不在当前会话内：{target_id}")
    delegator = getattr(tool_context, "child_delegator", None)
    restriction = child_staging_restriction(tool_context.context_snapshot)
    child_status = str(row.get("status") or "")
    if child_status in {"planned", "running"}:
        # A live child cannot have its existing grants narrowed by an inbox message.
        if restriction and row.get("profile") == CHILD_PROFILE_STAGED:
            registry = getattr(delegator, "registry", None)
            tools = tuple(row.get("tools") or ())
            if registry is None or set(tools) - set(readonly_tool_subset(registry, tools)):
                raise ToolRejected(f"author_constraint_{restriction}: 本轮禁止暂存，不能指挥仍可写入的协作子任务。")
        if not hasattr(agent_store, "enqueue_child_message"):
            raise ToolRejected("当前存储不支持运行中子代理收件箱。")
        try:
            delivered = agent_store.enqueue_child_message(target_id, message, sender="parent")
        except (KeyError, ValueError) as exc:
            raise ToolRejected(str(exc)) from exc
        if str(delivered.get("status") or "") == "delivered":
            return delivered
        if (
            str(delivered.get("code") or "") == "child-not-active"
            and str(delivered.get("child_status") or "") in {"succeeded", "failed"}
        ):
            child_status = str(delivered.get("child_status") or "")
        else:
            raise ToolRejected(str(delivered.get("reason") or delivered.get("code") or "发送补充指令失败。"))
    if child_status in {"cancelled", "outcome_unknown"}:
        raise ToolRejected(f"子任务处于终态 {child_status}，无法发送消息或续跑。")
    if child_status not in {"succeeded", "failed"}:
        raise ToolRejected(f"子任务状态异常（{child_status or 'unknown'}），无法发送消息。")

    if delegator is None or not hasattr(delegator, "continue_from"):
        raise ToolRejected("子任务续跑在当前运行里不可用（这一跑没有配置子任务执行器）。")
    started = await delegator.continue_from(
        {
            "child_run_id": target_id,
            "staging_restriction": restriction,
            "instruction": message,
            "budget": budget,
            "execution_mode": "sync" if wait else "background",
            "call_id": str(getattr(tool_context, "tool_call_id", "") or ""),
            "model_action_id": str(getattr(tool_context, "model_action_id", "") or ""),
        }
    )
    status = str(started.get("status") or "")
    if status == "refused":
        raise ToolRejected(str(started.get("reason") or "这次子任务续跑被服务端拒绝。"))
    if status == "succeeded":
        return {
            "status": "ok",
            "findings": str(started.get("findings") or ""),
            "sources": list(started.get("sources") or []),
            "source": dict(started.get("source") or {}),
            "version": dict(started.get("version") or {}),
            "completion": str(started.get("completion") or "unknown"),
            "stop_reason": str(started.get("stop_reason") or ""),
            "checked": list(started.get("checked") or []),
            "unverified": list(started.get("unverified") or []),
            "budget": dict(started.get("budget") or {}),
        }
    if status != "waiting":
        raise ToolRejected(f"子任务续跑没有登记成功：{status or '未知状态'}")
    if not wait:
        scheduler = getattr(delegator, "schedule_background_driver", None)
        if callable(scheduler):
            scheduler()
        return {
            "status": "dispatched",
            "execution_mode": "background",
            "child_run_id": str(started.get("child_run_id") or ""),
            "continued_from_child_run_id": str(started.get("continued_from_child_run_id") or target_id),
            "authorization": dict(started.get("authorization") or {}),
            "budget": dict(started.get("budget") or {}),
            "note": "原终态子任务已发起后台续跑；完成后系统会自动唤醒本会话并带回结果。",
        }
    raise ToolDeferred(
        "子任务续跑已经登记，等它回来之后继续。",
        metadata={
            "kind": "child_wait",
            "child_run_id": str(started.get("child_run_id") or ""),
            "authorization": dict(started.get("authorization") or {}),
            "budget": dict(started.get("budget") or {}),
        },
    )


async def _manage_subagents(tool_context: AgentToolContext, args: Any) -> Any:
    """父代理管理当前会话中的子代理（list / cancel / cancel_all）。"""

    from .agent_contracts import public_child_run

    _ensure_parent_context_for_subagent_control(tool_context)
    agent_store = getattr(tool_context, "agent_store", None)
    if agent_store is None or not hasattr(agent_store, "list_session_child_runs"):
        raise ToolRejected("当前运行不支持会话子代理管理。")
    session_id = str(tool_context.session_id or "")
    action = str(getattr(args, "action", "") or "").strip()
    if action == "list":
        rows = agent_store.list_session_child_runs(session_id, limit=24)
        projected = [item for item in (public_child_run(row) for row in rows) if item is not None]
        delegator = getattr(tool_context, "child_delegator", None)
        lookup = getattr(delegator, "live_progress_lookup", None) if delegator is not None else None
        if callable(lookup):
            for item in projected:
                if str(item.get("status") or "") != "running":
                    continue
                cid = str(item.get("child_run_id") or "")
                if not cid:
                    continue
                progress = lookup(cid)
                if isinstance(progress, Mapping) and progress:
                    item["progress"] = dict(progress)
        return {
            "status": "ok",
            "action": "list",
            "subagents": projected,
            "count": len(projected),
        }

    delegator = getattr(tool_context, "child_delegator", None)
    cancel_cb = getattr(delegator, "cancel_child", None) if delegator is not None else None

    async def _cancel_one(cid: str, row: Mapping[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {"child_run_id": cid, "outcome": "not_found"}
        parent_turn_id = str(row.get("parent_turn_id") or "")
        parent_turn = agent_store.get_turn(parent_turn_id) if parent_turn_id else None
        if parent_turn is None or str(parent_turn.get("session_id") or "") != session_id:
            return {"child_run_id": cid, "outcome": "not_found"}
        current_status = str(row.get("status") or "")
        if current_status in {"succeeded", "failed", "cancelled", "outcome_unknown"}:
            return {"child_run_id": cid, "outcome": "already_terminal", "status": current_status}
        if callable(cancel_cb):
            await cancel_cb(parent_turn_id, cid)
        else:
            agent_store.cancel_child_run(cid, error_code="author_cancelled")
        return {"child_run_id": cid, "outcome": "cancelled", "status": "cancelled"}

    if action == "cancel":
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for raw_id in list(getattr(args, "child_run_ids", None) or ()):
            cid = str(raw_id).strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            results.append(await _cancel_one(cid, agent_store.get_child_run(cid)))
        return {
            "status": "ok",
            "action": "cancel",
            "results": results,
            "cancelled_count": sum(1 for item in results if item.get("outcome") == "cancelled"),
        }

    if action == "cancel_all":
        rows = agent_store.list_session_child_runs(session_id, limit=100)
        results = []
        for row in rows:
            if str(row.get("status") or "") not in {"planned", "running"}:
                continue
            cid = str(row.get("child_run_id") or "")
            results.append(await _cancel_one(cid, row))
        return {
            "status": "ok",
            "action": "cancel_all",
            "results": results,
            "cancelled_count": sum(1 for item in results if item.get("outcome") == "cancelled"),
        }

    raise ToolRejected(f"不支持的 manage_subagents 操作：{action}")


def _story_tool_handlers() -> dict[str, ToolHandler]:
    """Bind the unique catalogue to handlers kept at their existing owners."""

    return dict((
        ('_analyze_chapter_semantics', _analyze_chapter_semantics),
        ('_analyze_story_change', _analyze_story_change),
        ('_apply_story_proposals', _apply_story_proposals),
        ('_reject_story_proposals', _reject_story_proposals),
        ('_apply_patch', _apply_patch),
        ('_ask_story_direction', _ask_story_direction),
        ('_ask_user_question', _ask_user_question),
        ('_calculate', _calculate),
        ('_create_story_audit', _create_story_audit),
        ('_delegate_readonly_analysis', _delegate_readonly_analysis),
        ('_delegate_staged_task', _delegate_staged_task),
        ('_define_subagent', _define_subagent),
        ('_continue_child_run', _continue_child_run),
        ('_send_subagent_message', _send_subagent_message),
        ('_manage_subagents', _manage_subagents),
        ('_create_story_card_set', _create_story_card_set),
        ('_create_story_delivery', _create_story_delivery),
        ('_create_story_narrative_run', _create_story_narrative_run),
        ('_create_story_setting_run', _create_story_setting_run),
        ('_create_story_relation_type', _create_story_relation_type),
        ('_create_material_extension_field', _create_material_extension_field),
        ('_diff_story_commit', _diff_story_commit),
        ('_discard_story_card_set', _discard_story_card_set),
        ('_find_story_semantic_references', _find_story_semantic_references),
        ('_forget_agent_memory', _forget_agent_memory),
        ('_get_agent_memory', _get_agent_memory),
        ('_get_agent_runtime', _get_agent_runtime),
        ('_get_current_context', _get_current_context),
        ('_creative_workflow', _creative_workflow),
        ('_suggest_creation_step', _suggest_creation_step),
        ('_create_goal', _create_goal_tool),
        ('_get_goal', _get_goal_tool),
        ('_preview_create_goal', _preview_create_goal),
        ('_preview_update_goal', _preview_update_goal),
        ('_update_goal', _update_goal_tool),
        ('_get_story_card_set', _get_story_card_set),
        ('_get_story_delivery', _get_story_delivery),
        ('_get_entity_resources', _get_entity_resources),
        ('_get_story_entity', _get_story_entity),
        ('_get_material_detail', _get_material_detail),
        ('_get_material_extension_properties', _get_material_extension_properties),
        ('_get_material_schema', _get_material_schema),
        ('_get_story_fact', _get_story_fact),
        ('_get_story_graph', _get_story_graph),
        ('_get_story_narrative_run', _get_story_narrative_run),
        ('_get_story_project', _get_story_project),
        ('_get_story_relationship', _get_story_relationship),
        ('_get_story_rules', _get_story_rules),
        ('_get_story_thread', _get_story_thread),
        ('_git_diff', _git_diff),
        ('_git_status', _git_status),
        ('_list_directory', _list_directory),
        ('_list_pending_proposals', _list_pending_proposals),
        ('_list_skills', _list_skills),
        ('_inspect_attached_skill_archive', _inspect_attached_skill_archive),
        ('_skill_store_search', _skill_store_search),
        ('_skill_store_inspect', _skill_store_inspect),
        ('_list_story_audits', _list_story_audits),
        ('_list_story_card_sets', _list_story_card_sets),
        ('_list_story_chapters', _list_story_chapters),
        ('_list_story_commits', _list_story_commits),
        ('_list_story_deliveries', _list_story_deliveries),
        ('_list_story_diagnostics', _list_story_diagnostics),
        ('_list_story_draft_candidates', _list_story_draft_candidates),
        ('_list_story_entities', _list_story_entities),
        ('_list_story_facts', _list_story_facts),
        ('_list_story_findings', _list_story_findings),
        ('_list_story_narrative_runs', _list_story_narrative_runs),
        ('_list_story_relation_types', _list_story_relation_types),
        ('_list_story_relationships', _list_story_relationships),
        ('_list_story_setting_candidates', _list_story_setting_candidates),
        ('_list_story_threads', _list_story_threads),
        ('_manage_skill', _manage_skill),
        ('_install_attached_skill_archive', _install_attached_skill_archive),
        ('_preview_apply_patch', _preview_apply_patch),
        ('_preview_apply_story_proposals', _preview_apply_story_proposals),
        ('_preview_create_story_relation_type', _preview_create_story_relation_type),
        ('_preview_create_material_extension_field', _preview_create_material_extension_field),
        ('_preview_reject_story_proposals', _preview_reject_story_proposals),
        ('_preview_direct_story_write', _preview_direct_story_write),
        ('_preview_forget_agent_memory', _preview_forget_agent_memory),
        ('_preview_manage_skill', _preview_manage_skill),
        ('_preview_install_attached_skill_archive', _preview_install_attached_skill_archive),
        ('_preview_propose_agent_memory', _preview_propose_agent_memory),
        ('_preview_reviewed_action', _preview_reviewed_action),
        ('_preview_run_bash', _preview_run_bash),
        ('_preview_run_story_narrative', _preview_run_story_narrative),
        ('_preview_stage_story_change', _preview_stage_story_change),
        ('_preview_story_context', _preview_story_context),
        ('_preview_story_delivery', _preview_story_delivery),
        ('_preview_write_chapter', _preview_write_chapter),
        ('_preview_write_file', _preview_write_file),
        ('_propose_agent_memory', _propose_agent_memory),
        ('_open_agent_history', _open_agent_history),
        ('_open_story_knowledge', _open_story_knowledge),
        ('_read_blueprint', _read_blueprint),
        ('_get_plot_changes', _get_plot_changes),
        ('_propose_plot_patch', _propose_plot_patch),
        ('_read_plot_graph', _read_plot_graph),
        ('_read_plot_node', _read_plot_node),
        ('_request_plot_confirmation', _request_plot_confirmation),
        ('_stage_plot_graph', _stage_plot_graph),
        ('_validate_plot_graph', _validate_plot_graph),
        ('_read_chapter_settlement', _read_chapter_settlement),
        ('_run_chapter_settlement', _run_chapter_settlement),
        ('_run_chapter_seam_review', _run_chapter_seam_review),
        ('_run_blind_reader_review', _run_blind_reader_review),
        ('_propose_canon_from_settlement', _propose_canon_from_settlement),
        ('_read_story_time_model', _read_story_time_model),
        ('_read_material_state_at_position', _read_material_state_at_position),
        ('_query_story_state', _query_story_state),
        ('_stage_story_changeset', _stage_story_changeset),
        ('_trace_story_evidence', _trace_story_evidence),
        ('_validate_story_changeset', _validate_story_changeset),
        ('_read_chapter', _read_chapter),
        ('_read_file', _read_file),
        ('_read_document', _read_document),
        ('_tool_search', search_deployable_tools),
        ('_request_tool_capabilities', _request_tool_capabilities),
        ('_replace_story_card', _replace_story_card),
        ('_run_bash', _run_bash),
        ('_run_story_narrative', _run_story_narrative),
        ('_search_agent_memory', _search_agent_memory),
        ('_search_agent_history', _search_agent_history),
        ('_search_files', _search_files),
        ('_search_story', _search_story),
        ('_search_story_context', _search_story_context),
        ('_select_story_card', _select_story_card),
        ('_stage_blueprint_proposal', _stage_blueprint_proposal),
        ('_stage_style_profile', _stage_style_profile),
        ('_compile_scene_style', _compile_scene_style),
        ('_check_prose_style', _check_prose_style),
        ('_analyze_style_sample', _analyze_style_sample),
        ('_stage_chapter_change', _stage_chapter_change),
        ('_stage_chapter_draft_segment', _stage_chapter_draft_segment),
        ('_finalize_chapter_draft', _finalize_chapter_draft),
        ('_stage_entity_change', _stage_entity_change),
        ('_stage_fact_change', _stage_fact_change),
        ('_stage_material_change', _stage_material_change),
        ('_write_story_time_model', _write_story_time_model),
        ('_create_story_position', _create_story_position),
        ('_add_story_position_precedence', _add_story_position_precedence),
        ('_stage_relationship_change', _stage_relationship_change),
        ('_stage_semantic_refactor', _stage_semantic_refactor),
        ('_stage_story_change', _stage_story_change),
        ('_stage_story_draft_candidate', _stage_story_draft_candidate),
        ('_stage_story_setting_candidates', _stage_story_setting_candidates),
        ('_stage_thread_change', _stage_thread_change),
        ('_update_story_card', _update_story_card),
        ('_view_skill', _view_skill),
        ('_web_fetch', _web_fetch),
        ('_web_search', _web_search),
        ('_write_chapter', _write_chapter),
        ('_write_file', _write_file),
    ))


def build_story_tool_registry() -> AgentToolRegistry:
    """Compatibility facade for the single tool catalogue and gateway.

    Enabled signed plugins may contribute read-only tools (manifest schema 2). Their
    definitions go through the same gateway, so approval, auditing and result limits
    are not reimplemented here. A broken plugin must never remove the core catalogue.
    """
    registry = AgentToolRegistry(build_story_tool_catalog(_story_tool_handlers()))
    try:
        from .plugin_host import get_plugin_manager

        for definition in get_plugin_manager().agent_tool_definitions():
            try:
                registry.register(definition)
            except ValueError as exc:
                logger.warning("Plugin tool %s was not registered: %s", definition.name, exc)
    except Exception as exc:  # noqa: BLE001 - plugin host failure must not hide core tools
        logger.warning("Plugin tools could not be loaded: %s", exc)
    return registry
