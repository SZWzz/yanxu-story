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

from .agent_authorization import decide_tool_authorization, normalize_authorization_mode
from .agent_tool_registry import (
    MAX_CONTEXT_TOOL_RESULT_CHARS,
    MAX_STORY_RULES_TOOL_RESULT_CHARS,
    build_story_tool_catalog,
)
from .agent_tool_blueprints import (
    read_blueprint as _read_blueprint,
    stage_blueprint_proposal as _stage_blueprint_proposal,
)
from .agent_tool_contracts import (
    AgentToolContext,
    ToolAccess,
    ToolDefinition,
    ToolHandler,
    ToolPreview,
    _agent_idempotency_key,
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
    ListCardSetsArgs,
    ListNarrativeRunsArgs,
    ListDraftCandidatesArgs,
    ListDeliveriesArgs,
    ReadChapterArgs,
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
    read_utf8_file as _read_utf8_file,
    search_files as _search_files_impl,
    unique_withheld as _unique_withheld,
    write_file as _write_file_impl,
)
from .agent_tool_proposals import (
    _apply_story_proposals,
    _chapter_change_values,
    _fact_values,
    _relationship_values,
    _source_revision,
    _stage_chapter_change,
    _stage_entity_change,
    _stage_fact_change,
    _stage_material_change,
    _stage_relationship_change,
    _stage_semantic_refactor,
    _stage_story_change,
    _stage_thread_change,
    _stage_typed_proposal,
    _thread_change_values,
    _preview_apply_story_proposals,
)
from .story_material_candidates import bounded_changes as bounded_material_changes
from .story_write_coordinator import preview_record_change
from .agent_tool_skills import (
    list_skills as _list_skills,
    manage_skill as _manage_skill,
    preview_manage_skill as _preview_manage_skill,
    skill_runtime as _skill_runtime,
    view_skill as _view_skill,
)
from .agent_tool_story_reads import (
    _analyze_chapter_semantics,
    _diff_story_commit,
    _find_story_semantic_references,
    _get_story_card_set,
    _get_story_delivery,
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
    RELATION_TYPES,
    RELATION_VISIBILITIES,
    RELATION_TYPE_ALIASES_BY_ID,
    THREAD_STATUSES,
    StoryStateError,
    StoryStateStore,
    canonical_relation_type,
)
from .utils import get_note_content
MAX_TOOL_ARGS_CHARS = 240_000


async def _get_current_context(ctx: AgentToolContext, args: _NoArgs) -> dict[str, Any]:
    """Bind the extracted handler to the legacy injectable context builder."""

    return await _get_current_context_impl(ctx, args, build_context_fn=build_context)


async def _get_story_rules(ctx: AgentToolContext, args: _NoArgs) -> dict[str, Any]:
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


class AgentPlanBudgetExceeded(RuntimeError):
    """The current execution plan has used its server-owned mutation budget."""

    code = "agent_plan_budget_exhausted"

    def __init__(self, limit: int, completed: int) -> None:
        self.limit = max(0, int(limit))
        self.completed = max(0, int(completed))
        self.message = (
            f"Agent 本轮已完成 {self.completed} 个变更，达到计划变更预算（{self.limit}），"
            "已停止继续写入。请基于当前进度发送更小的后续任务。"
        )
        super().__init__(self.message)


class AgentPlanPhaseViolation(RuntimeError):
    """A model attempted to mutate before the mandatory inspection phase."""

    code = "agent_plan_phase_violation"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or "Agent 在读取当前上下文前尝试写入，已阻止本次变更。"
        super().__init__(self.message)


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
    _last_signature: str = field(default="", init=False, repr=False)
    _identical_consecutive: int = field(default=0, init=False, repr=False)
    _empty_consecutive: int = field(default=0, init=False, repr=False)
    _identical_state_consecutive: int = field(default=0, init=False, repr=False)
    _last_state_fingerprint: str = field(default="", init=False, repr=False)
    _state_history: list[str] = field(default_factory=list, init=False, repr=False)
    _error_consecutive: int = field(default=0, init=False, repr=False)
    _mutation_count: int = field(default=0, init=False, repr=False)
    _inspection_complete: bool = field(default=False, init=False, repr=False)
    _verification_complete: bool = field(default=False, init=False, repr=False)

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

    @property
    def mutation_count(self) -> int:
        return self._mutation_count

    @property
    def inspection_complete(self) -> bool:
        return self._inspection_complete

    @property
    def verification_complete(self) -> bool:
        return self._verification_complete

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

    def before_call(self, tool_name: str, raw_args: Any, *, mutating: bool = False) -> None:
        signature = f"{str(tool_name).strip()}:{_tool_args_hash(raw_args)}"
        if signature == self._last_signature:
            self._identical_consecutive += 1
        else:
            self._last_signature = signature
            self._identical_consecutive = 1
        if self._identical_consecutive >= max(2, int(self.max_identical_consecutive)):
            raise AgentLoopCircuitOpen(
                "duplicate_tool_call",
                f"Agent 已连续重复调用相同工具和参数（{tool_name}），为避免原地循环已停止。",
            )
        if mutating:
            if self.require_inspection and not self._inspection_complete:
                raise AgentPlanPhaseViolation()
            if self.max_mutations is not None and self._mutation_count >= self.max_mutations:
                raise AgentPlanBudgetExceeded(self.max_mutations, self._mutation_count)
            self._mutation_count += 1
            self._verification_complete = False

    def observe_result(
        self,
        result: Any,
        *,
        tool_name: str = "",
        read_only: bool = False,
    ) -> None:
        if read_only:
            self._inspection_complete = True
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
        # A successful mutation can legitimately return the same compact
        # status (for example ``{"applied": true}``) while changing a
        # different record. State-fingerprint convergence is therefore only
        # meaningful for read-only inspection results; exact duplicate calls
        # remain guarded above for all tools.
        if not _empty_tool_result(result) and read_only and not error_result:
            state_fingerprint = _tool_args_hash(result)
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
        else:
            self._error_consecutive = 0
        if self._error_consecutive >= 3:
            raise AgentLoopCircuitOpen(
                "repeated_tool_error",
                f"Agent 连续收到 {self._error_consecutive} 次工具错误，已停止以避免发散。",
            )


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
        }
    )
    baseline["preview_hash"] = digest
    frozen["approval_baseline"] = baseline
    return frozen


_VERSION_BOUND_TOOLS = frozenset(
    {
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
    requested_target = next(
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
    return {
        **dict(result),
        "affected": affected,
        "status": "committed",
        "commit_id": committed["commit"]["id"],
        "applied": _bounded(committed.get("applied") or {}, 24_000),
        "before_hash": before_hash,
        "after_hash": after_hash,
        "message": "作者已确认，故事正典已更新并记录为 Story Commit。",
    }


def _diff_preview(before: str, after: str, path: str) -> str:
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"{path} (before)",
            tofile=f"{path} (after)",
            n=3,
        )
    )
    return diff[:12_000] + ("\n…" if len(diff) > 12_000 else "")




















class AgentToolRegistry:
    """Single runtime registry and authorization gateway for Agent tools."""

    def __init__(self, definitions: list[ToolDefinition] | None = None) -> None:
        self._definitions: dict[str, ToolDefinition] = {}
        for definition in definitions or []:
            self.register(definition)

    def register(self, definition: ToolDefinition) -> None:
        name = str(definition.name).strip()
        if not name:
            raise ValueError("tool name is required")
        if name in self._definitions:
            raise ValueError(f"duplicate StoryIDE agent tool: {name}")
        self._definitions[name] = definition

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
        args = definition.args_model.model_validate(parsed_args)
        preview: Mapping[str, Any]
        if definition.preview is None:
            preview = {
                "operation": definition.name,
                "summary": definition.description,
                "target": definition.name,
                "risk": definition.risk_level,
                "reversible": definition.access == "propose",
            }
        else:
            preview = definition.preview(context, args)
        result = {
            "operation_id": operation_id,
            "tool_name": definition.name,
            "category": definition.category,
            "access": definition.access,
            **dict(preview),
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
        try:
            args = _definition.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolArgsInvalid(f"Invalid arguments for {_definition.name}: {exc}") from exc
        if tool_context.loop_guard is not None:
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
        authorization = decide_tool_authorization(
            _definition,
            normalize_authorization_mode(tool_context.authorization_mode),
        )
        if _definition.access != "read" and tool_context.is_cancelled is not None and tool_context.is_cancelled():
            # 作者按了停止之后，**还没开始**的写不许开始。放在授权判定之后、`create_operation`
            # 之前，而且在 journal 分支之外：这条规则不该只在「要审批」的工具上成立，
            # 也不该由 handler 自觉 —— 今天全仓只有 `run_bash` 自己看了这个标志。
            # 一笔没开始的写不留待对账的 operation 行（那会被恢复报成 unknown）。
            raise ToolCancelled("The Agent run was cancelled before this write started.")
        binding = tool_context.approved_interactions.get(tool_call_id)
        operation_id = ""
        approval_preview: Mapping[str, Any] = {}
        journal = tool_context.operation_journal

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

        if journal is not None and (
            _definition.requires_approval or _definition.access == "author_action"
        ):
            expected_args_hash = _tool_args_hash(raw_args)
            if authorization.requires_user_approval:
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
                            metadata={"kind": "approval"},
                        )
                    raise ToolRejected("approved interaction is missing or stale")
                approved_args_hash = str(binding.get("args_hash") or "")
                if approved_args_hash != expected_args_hash:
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
                # Provider call IDs are transport labels. Replaying the exact
                # same registered tool and complete argument fingerprint in a
                # retry must return its receipt even if the provider generated
                # a new ID. Similar names or partially matching arguments do
                # not qualify.
                result = prior_applied.get("result")
                if tool_context.loop_guard is not None:
                    tool_context.loop_guard.mark_server_verification()
                    tool_context.loop_guard.observe_result(
                        result,
                        tool_name=_definition.name,
                        read_only=False,
                    )
                if serialized_size(result) > _definition.max_result_chars:
                    return payload_too_large(_definition.max_result_chars)
                return _bounded(result, _definition.max_result_chars)
            prior_identity = journal.get_operation(operation_id)
            prior_result = (prior_identity or {}).get("result")
            if (
                prior_identity is not None
                and str(prior_identity.get("status") or "") == "reconciled"
                and isinstance(prior_result, Mapping)
                and prior_result.get("reconciled_as") == "not_applied"
            ):
                # A proven non-application is safe to execute as a new attempt,
                # but the old terminal journal row remains immutable. Scope the
                # new identity to this retry attempt and refresh its preview.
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
                    "authorization_grant": "session" if not authorization.requires_user_approval else "author",
                }
            operation = journal.create_operation(
                operation_id=operation_id,
                turn_id=tool_context.turn_id,
                attempt_id=tool_context.attempt_id,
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
                if tool_context.loop_guard is not None:
                    tool_context.loop_guard.mark_server_verification()
                return operation.get("result")
            journal.update_operation(
                operation_id,
                status="running",
                expected_statuses=("planned",),
                **lease_kwargs(),
            )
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
        if tool_context.loop_guard is not None:
            # 计数放在授权之后：被挂起、被拒、参数不对的那一笔**没有写**。
            # 把它算成一次写，会让「写完必须核对」那道门在一笔根本没发生的写之后拦住收尾。
            tool_context.loop_guard.before_call(
                _definition.name,
                raw_args,
                mutating=_definition.access != "read",
            )
        operation_status: str | None = None
        try:
            if journal is not None and operation_id:
                frozen_preview = _freeze_approval_baseline(approval_preview, raw_args)
                frozen_baseline = dict(frozen_preview.get("approval_baseline") or {})
                if str(frozen_baseline.get("preview_hash") or "") != str(
                    tool_context.approval_baseline.get("preview_hash") or ""
                ):
                    raise ToolRejected("approval_stale: approved preview integrity changed; reapproval required")
                args = _bind_approved_revision_args(
                    _definition.name,
                    args,
                    tool_context.approval_baseline,
                    raw_args,
                )
            if journal is not None and operation_id and not lease_is_valid():
                raise ToolRejected("approved operation lease is no longer active")
            result = _definition.handler(tool_context, args)
            if inspect.isawaitable(result):
                result = await result
            if _definition.auto_commit_on_approval and operation_id:
                result = _commit_approved_story_proposal(tool_context, result)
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
                    raise ToolRejected("approved operation result does not match the preview")
                if isinstance(result, Mapping) and result.get("timed_out"):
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
                    journal.update_operation(
                        operation_id,
                        status="applied",
                        result=_operation_result(result),
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "applied"
                    if tool_context.loop_guard is not None:
                        tool_context.loop_guard.mark_server_verification()
            if tool_context.loop_guard is not None:
                tool_context.loop_guard.observe_result(
                    result,
                    tool_name=_definition.name,
                    read_only=_definition.access == "read",
                )
            if serialized_size(result) > _definition.max_result_chars:
                return payload_too_large(_definition.max_result_chars)
            return _bounded(result, _definition.max_result_chars)
        except AgentLoopCircuitOpen:
            # This is a harness-level stop signal, not a recoverable
            # tool failure.  Let the service finalize the run with a
            # dedicated code instead of giving the model another retry.
            raise
        except ToolOutcome as exc:
            if journal is not None and operation_id and operation_status is None and lease_is_valid():
                stale = _definition.name in ({"write_file", "apply_patch", "manage_skill", "write_chapter"} | _VERSION_BOUND_TOOLS) and any(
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
                            # Direct registry unit tests may not have an
                            # interaction row; the operation journal is
                            # still the authoritative stale fact.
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
            raise
        except Exception as exc:
            if journal is not None and operation_id and operation_status is None and lease_is_valid():
                stale = _definition.name in ({"write_file", "apply_patch", "manage_skill", "write_chapter"} | _VERSION_BOUND_TOOLS) and any(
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

        visible: list[ToolDefinition] = []
        for definition in self._definitions.values():
            authorization = decide_tool_authorization(
                definition,
                normalize_authorization_mode(getattr(context, "authorization_mode", "ask")),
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
                        "relation_type": canonical_relation_type(normalized_after["relation_type"]),
                    }
            elif isinstance(args, StageFactChangeArgs):
                normalized_after = _fact_values(current or None, args)
            elif isinstance(args, StageThreadChangeArgs):
                normalized_after = _thread_change_values(current or None, args)
            elif isinstance(args, StageChapterChangeArgs):
                normalized_after = _chapter_change_values(ctx, current or None, args)
            elif isinstance(args, StageMaterialChangeArgs):
                normalized_after = bounded_material_changes(args.changes)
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
        "summary": "执行一项经过作者审批的 StoryIDE 项目操作",
        "target": str(target),
        "risk": "medium",
        "request": bounded_value(data, 4_000),
        "reversible": True,
        "project_id": ctx.project_id,
    }




def _preview_write_file(ctx: AgentToolContext, args: WriteFileArgs) -> Mapping[str, Any]:
    return _preview_write_file_impl(ctx, args, sha256_text=_sha256_text, diff_preview=_diff_preview)


def _preview_write_chapter(ctx: AgentToolContext, args: WriteChapterArgs) -> Mapping[str, Any]:
    adapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store)
    chapter = adapter.get(args.chapter_id, include_content=True)
    if chapter is None:
        raise StoryStateError("chapter not found")
    current_revision_id = str(chapter.get("current_revision_id") or "")
    if args.expected_revision_id and args.expected_revision_id != current_revision_id:
        raise StoryStateError("chapter revision changed since it was read")
    current = str(chapter.get("content") or "")
    fingerprint = content_fingerprint(current)
    return {
        "operation": "write_chapter",
        "summary": f"将完整内容写入正典章节「{chapter.get('title') or args.chapter_id}」，并记录 Story Commit",
        "target": str(chapter.get("note_path") or args.chapter_id),
        "chapter_id": args.chapter_id,
        "chapter_title": str(chapter.get("title") or ""),
        "expected_revision_id": current_revision_id,
        "risk": "medium",
        "canonical": True,
        "story_commit": True,
        "before_hash": _sha256_text(current),
        "after_hash": _sha256_text(args.content),
        "diff": _diff_preview(current, args.content, str(chapter.get("note_path") or args.chapter_id)),
        "approval_baseline": {
            "target_id": args.chapter_id,
            "record_type": "chapter",
            "record_revision": current_revision_id,
            "chapter_revision_id": current_revision_id,
            "record_updated_at": str(chapter.get("updated_at") or "") or None,
            "file_fingerprint": fingerprint,
            "source_fingerprint": fingerprint,
            "note_path": str(chapter.get("note_path") or ""),
        },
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


async def _search_files(ctx: AgentToolContext, args: SearchFilesArgs) -> dict[str, Any]:
    return await _search_files_impl(ctx, args, chapter_verdict=_chapter_verdict)


async def _write_file(ctx: AgentToolContext, args: WriteFileArgs) -> dict[str, Any]:
    return await _write_file_impl(ctx, args, sha256_text=_sha256_text, tool_args_hash=_tool_args_hash)


async def _write_chapter(ctx: AgentToolContext, args: WriteChapterArgs) -> dict[str, Any]:
    adapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store)
    chapter = adapter.get(args.chapter_id, include_content=False)
    if chapter is None:
        raise StoryStateError("chapter not found")
    old_content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or ""))
    expected_content_fingerprint = str(ctx.approval_baseline.get("file_fingerprint") or "")
    if not expected_content_fingerprint:
        raise ToolRejected("approval_stale: approved preview has no file fingerprint; reapproval required")
    operation_id = ctx.operation_id or f"agent-chapter-{uuid.uuid4().hex}"
    message = str(args.author_message or f"Agent 写入 {chapter.get('title') or '章节'}").strip()
    message = f"{message} [agent-operation:{operation_id}]"
    operation_args_hash = _tool_args_hash(
        {
            "tool": "write_chapter",
            "chapter_id": args.chapter_id,
            "content": args.content,
            "expected_revision_id": args.expected_revision_id,
            "expected_content_fingerprint": expected_content_fingerprint,
            "author_message": args.author_message,
        }
    )

    def create_story_commit(_updated: Mapping[str, Any]) -> dict[str, Any]:
        return ctx.store.create_commit(message=message, author="author via Agent")

    updated = adapter.update(
        args.chapter_id,
        expected_revision_id=args.expected_revision_id,
        expected_content_fingerprint=expected_content_fingerprint,
        content=args.content,
        content_supplied=True,
        author="author via Agent",
        operation_id=operation_id,
        operation_args_hash=operation_args_hash,
        after_update=create_story_commit,
    )
    if updated is None:
        raise StoryStateError("chapter not found")
    from .document_service import DocumentService

    stored_result = DocumentService(ctx.store, ctx.notes_root).documents.operation_result(operation_id) or {}
    commit = stored_result.get("callback_result")
    if not isinstance(commit, Mapping):
        raise StoryStateError("chapter operation did not record its Story Commit result")
    if ctx.loop_guard is not None:
        # The document operation receipt and its Story Commit are durable
        # server-owned postflight evidence. A second model read would not add
        # confidence after this readback and can trigger an unnecessary loop.
        ctx.loop_guard.mark_server_verification()
    base_revision = next(
        (
            revision
            for revision in ctx.store.list_chapter_revisions(args.chapter_id)
            if revision["id"] == args.expected_revision_id
        ),
        None,
    )
    return {
        "project_id": ctx.project_id,
        "status": "committed",
        "chapter": _bounded(updated, 32_000),
        "commit": _bounded(commit, 24_000),
        "operation_id": operation_id,
        "before_hash": str((base_revision or {}).get("content_hash") or _sha256_text(old_content or "")),
        "after_hash": str(stored_result.get("content_fingerprint") or _sha256_text(args.content)),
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
    state = ctx.context_snapshot.get("_tool_routing_runtime_state")
    capability_tools = ctx.context_snapshot.get("_tool_routing_capability_tools")
    candidate_names = set(ctx.context_snapshot.get("_tool_routing_candidate_names") or ())
    eligible_groups = set(ctx.context_snapshot.get("_tool_routing_eligible_groups") or ())
    if not isinstance(state, dict) or not isinstance(capability_tools, Mapping):
        return {"groups": [{"capability": group, "status": "unavailable"} for group in args.groups]}
    calls = int(state.get("discovery_calls") or 0)
    expansions = int(state.get("expansion_count") or 0)
    if calls >= 3:
        return {"groups": [{"capability": group, "status": "limit_reached"} for group in args.groups]}
    state["discovery_calls"] = calls + 1
    available_names = set(ctx.available_tool_names or ())
    results: list[dict[str, str]] = []
    requested: list[str] = []
    for group in args.groups:
        names = [str(name) for name in capability_tools.get(group, ()) if str(name)]
        if not names or not set(names) <= candidate_names:
            status = "unavailable"
        elif all(name in available_names for name in names):
            status = "already_available"
        elif group not in eligible_groups:
            status = "unavailable"
        elif expansions >= 2:
            status = "limit_reached"
        else:
            status = "requested"
            requested.append(group)
        results.append({"capability": group, "status": status})
    pending = state.setdefault("pending_capability_requests", {})
    if isinstance(pending, dict) and ctx.tool_call_id and requested:
        pending[str(ctx.tool_call_id)] = requested
    return {"groups": results, "note": "requested means declarations queued for the next safe batch boundary"}
































def _story_tool_handlers() -> dict[str, ToolHandler]:
    """Bind the unique catalogue to handlers kept at their existing owners."""

    return dict((
        ('_analyze_chapter_semantics', _analyze_chapter_semantics),
        ('_apply_story_proposals', _apply_story_proposals),
        ('_apply_patch', _apply_patch),
        ('_ask_story_direction', _ask_story_direction),
        ('_ask_user_question', _ask_user_question),
        ('_create_story_audit', _create_story_audit),
        ('_create_story_card_set', _create_story_card_set),
        ('_create_story_delivery', _create_story_delivery),
        ('_create_story_narrative_run', _create_story_narrative_run),
        ('_create_story_setting_run', _create_story_setting_run),
        ('_diff_story_commit', _diff_story_commit),
        ('_discard_story_card_set', _discard_story_card_set),
        ('_find_story_semantic_references', _find_story_semantic_references),
        ('_forget_agent_memory', _forget_agent_memory),
        ('_get_agent_memory', _get_agent_memory),
        ('_get_agent_runtime', _get_agent_runtime),
        ('_get_current_context', _get_current_context),
        ('_get_story_card_set', _get_story_card_set),
        ('_get_story_delivery', _get_story_delivery),
        ('_get_story_entity', _get_story_entity),
        ('_get_material_detail', _get_material_detail),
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
        ('_preview_apply_patch', _preview_apply_patch),
        ('_preview_apply_story_proposals', _preview_apply_story_proposals),
        ('_preview_forget_agent_memory', _preview_forget_agent_memory),
        ('_preview_manage_skill', _preview_manage_skill),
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
        ('_read_chapter', _read_chapter),
        ('_read_file', _read_file),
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
        ('_stage_chapter_change', _stage_chapter_change),
        ('_stage_entity_change', _stage_entity_change),
        ('_stage_fact_change', _stage_fact_change),
        ('_stage_material_change', _stage_material_change),
        ('_stage_relationship_change', _stage_relationship_change),
        ('_stage_semantic_refactor', _stage_semantic_refactor),
        ('_stage_story_change', _stage_story_change),
        ('_stage_story_draft_candidate', _stage_story_draft_candidate),
        ('_stage_story_setting_candidates', _stage_story_setting_candidates),
        ('_stage_thread_change', _stage_thread_change),
        ('_update_story_card', _update_story_card),
        ('_view_skill', _view_skill),
        ('_write_chapter', _write_chapter),
        ('_write_file', _write_file),
    ))


def build_story_tool_registry() -> AgentToolRegistry:
    """Compatibility facade for the single tool catalogue and gateway."""

    return AgentToolRegistry(build_story_tool_catalog(_story_tool_handlers()))
