"""Author interactions, discovery, delegation, blueprints and style checks."""

from __future__ import annotations

from collections.abc import Mapping

from .agent_blueprint_intent import BLUEPRINT_WRITING_GUIDANCE
from .agent_tool_contracts import ToolDefinition, ToolHandler
from .agent_tool_schemas import (
    AnalyzeStyleSampleArgs,
    AskStoryDirectionArgs,
    AskUserQuestionArgs,
    CheckProseStyleArgs,
    CompileSceneStyleArgs,
    ContinueChildRunArgs,
    DefineSubagentArgs,
    DelegateReadonlyAnalysisArgs,
    DelegateStagedTaskArgs,
    ManageSubagentsArgs,
    ProposeCanonFromSettlementArgs,
    ReadBlueprintArgs,
    ReadChapterSettlementArgs,
    RequestToolCapabilitiesArgs,
    RunBlindReaderReviewArgs,
    RunChapterSeamReviewArgs,
    RunChapterSettlementArgs,
    SendSubagentMessageArgs,
    StageBlueprintProposalArgs,
    StageStyleProfileArgs,
    ToolSearchArgs,
)


def collaboration_tools(handlers: Mapping[str, ToolHandler]) -> tuple[ToolDefinition, ...]:
    return (
        ToolDefinition(
            name="ask_story_direction",
            description=(
                "Ask the author to choose the next story direction. First inspect the current chapter, then generate "
                "one specific question and two to four distinct chapter-grounded options. This only pauses for the "
                "author's answer; it does not create a static card set, change canon, or require approval."
            ),
            args_model=AskStoryDirectionArgs,
            category="conversation.story_direction",
            access="read",
            sequential=True,
            handler=handlers['_ask_story_direction'],
        ),
        ToolDefinition(
            name="draw_cards",
            description=(
                "Legacy compatibility alias for the retired static-card vocabulary. The Agent-first flow uses "
                "ask_story_direction instead."
            ),
            args_model=AskStoryDirectionArgs,
            category="conversation.story_direction",
            access="read",
            model_visible=False,
            legacy=True,
            sequential=True,
            handler=handlers['_ask_story_direction'],
        ),
        ToolDefinition(
            name="ask_user_question",
            description="Ask the author one blocking question before continuing the task.",
            args_model=AskUserQuestionArgs,
            category="conversation.question",
            access="read",
            handler=handlers['_ask_user_question'],
        ),
        ToolDefinition(
            name="tool_search",
            description=(
                "Find operations by task, object or exact tool name (e.g. 章节蓝图, 盲读, read_chapter). "
                "Search only. Call request_tool_capabilities with the returned group IDs to load deferred tools."
            ),
            args_model=ToolSearchArgs,
            category="conversation.question.discovery",
            access="read",
            max_result_chars=4_000,
            handler=handlers['_tool_search'],
        ),
        ToolDefinition(
            name="request_tool_capabilities",
            description=(
                "Request 1-3 named capability groups for the next batch boundary; never executes tools, grants "
                "approval, or changes phase. Each group returns status/resolution independently (available, "
                "needs_clarification, needs_approval, deployment_hidden, not_registered). Use materials.apply "
                "for author-approved pending IDs; materials.propose only stages new ones."
            ),
            args_model=RequestToolCapabilitiesArgs,
            category="conversation.question.discovery",
            access="read",
            sequential=True,
            max_result_chars=1_600,
            handler=handlers['_request_tool_capabilities'],
        ),
        # 只读子任务（HA05 首版）：模型可以在当前任务范围内显式委派一次只读分析。它不写正典、
        # 不改权限、不执行命令，也不能再委派 —— 权限交集与限额由服务端算（`agent_child_policy`）。
        ToolDefinition(
            name="delegate_readonly_analysis",
            description=(
                "Read only within scope, split audits by chapter. No commands, permission changes or nesting. "
                "Up to 12 children per parent, 64 requests each (default 48). Built-in experts: "
                "subagent_type, max 3 requests. Retries share the original budget. "
                "Check completion, delivery_state, sources, gaps, stop reason and requested/granted/charged "
                "counts. Never report partial verification as complete."
            ),
            args_model=DelegateReadonlyAnalysisArgs,
            category="agent.delegation",
            access="read",
            # 同批多委派会按源顺序逐个登记，并把全部 `ToolDeferred` 聚合成同一次 `child_wait`
            # 挂起批次；全部子任务终态后父任务只续跑一次并收齐全部结果。保持 `sequential=True`
            # 可确保登记顺序、名额/预算准入与幂等冲突判定完全确定。
            sequential=True,
            handler=handlers['_delegate_readonly_analysis'],
        ),
        ToolDefinition(
            name="delegate_staged_task",
            description=(
                "Delegate a focused task and wait. Only authorized reads and reviewable staging without extra "
                "approval prompts. No canon writes, proposal decisions, permission changes, commands or further "
                "delegation. Never bypass chapter plot review. For larger tasks, split by chapter or module. Up to 12 children per "
                "parent, 64 model requests per child (default 48)."
            ),
            args_model=DelegateStagedTaskArgs,
            category="agent.delegation",
            access="propose",
            requires_approval=False,
            risk_level="low",
            side_effects=("candidate_write",),
            sequential=True,
            handler=handlers['_delegate_staged_task'],
        ),
        ToolDefinition(
            name="define_subagent",
            description=(
                "Define a reusable session-scoped subagent configuration (preferences, review criteria, default "
                "profile, model_tier, and default tool subset) stored on the current session (max 16 per session). "
                "Invoke it later via subagent_type on delegate_readonly_analysis or delegate_staged_task. "
                "Definitions never widen parent permissions, tools, or POV scope, and cannot be called from "
                "inside a child run (max_depth=1)."
            ),
            args_model=DefineSubagentArgs,
            category="agent.delegation",
            access="read",
            sequential=True,
            handler=handlers['_define_subagent'],
        ),
        ToolDefinition(
            name="continue_child_run",
            description=(
                "Continue a terminal (succeeded/failed) child run in the same project and session by reusing its "
                "durable RB01 transcript archive. The continuation creates a NEW child run row linked via "
                "continued_from_child_run_id (the original row and attempts stay immutable), inherits the prior "
                "child's exact profile, tools, material_refs, role, custom agent, target scope, and scope_fact "
                "(cannot widen scope or escalate tools), and cannot be called from inside a child run (max_depth=1)."
            ),
            args_model=ContinueChildRunArgs,
            category="agent.delegation",
            access="read",
            sequential=True,
            handler=handlers['_continue_child_run'],
        ),
        ToolDefinition(
            name="send_subagent_message",
            description=(
                "Send a message to a subagent in the current project and session. If the target child is "
                "planned or running, the message is durably queued and injected into its next model turn "
                "without blocking the parent (mid-run steering). If it is terminal (succeeded/failed), "
                "starts a continuation from its archive (non-blocking background by default, or pass "
                "wait=true to wait synchronously). Cannot target cancelled/outcome_unknown children, "
                "cross-session children, or be called from inside a child run (max_depth=1)."
            ),
            args_model=SendSubagentMessageArgs,
            category="agent.delegation",
            access="read",
            sequential=True,
            handler=handlers['_send_subagent_message'],
        ),
        ToolDefinition(
            name="manage_subagents",
            description=(
                "List or cancel subagents scoped strictly to the current project and session. "
                "action='list' returns safe public projections; action='cancel' cancels the named "
                "child_run_ids; action='cancel_all' cancels all active (planned/running) children in "
                "this session. Cannot be called from inside a child run (max_depth=1)."
            ),
            args_model=ManageSubagentsArgs,
            category="agent.delegation",
            access="read",
            sequential=True,
            handler=handlers['_manage_subagents'],
        ),
        # 蓝图（B09）：读当前规划 + 暂存提案。目录里**没有** adopt 工具：采用只属于作者。
        ToolDefinition(
            name="read_blueprint",
            description=(
                "Read the current blueprint (full book, or the chapter this task is bound to) and return the "
                "server-owned target fingerprints needed before staging a proposal. Read-only: it never adopts "
                "a version and never writes prose. Book scope is book-level planning only; chapter blueprints "
                "use scope_key 'chapter:<id>'."
            ),
            args_model=ReadBlueprintArgs,
            category="blueprint.read",
            access="read",
            handler=handlers['_read_blueprint'],
        ),
        ToolDefinition(
            name="read_chapter_settlement",
            description=(
                "Read the effective and latest continuity settlement observations for a chapter "
                "(actual exit state, deviations from planned blueprint exit, new facts, resolved threads, "
                "and dynamic freshness). Read-only and chapter/POV-scope protected."
            ),
            args_model=ReadChapterSettlementArgs,
            category="blueprint.read",
            access="read",
            handler=handlers["_read_chapter_settlement"],
        ),
        ToolDefinition(
            name="run_chapter_settlement",
            description=(
                "Generate an append-only chapter continuity settlement observation from written prose "
                "using the configured model. Never mutates canon entities, facts, threads, prose, or "
                "adopted blueprints. Returns explicit failure status when the provider fails or is unavailable."
            ),
            args_model=RunChapterSettlementArgs,
            category="blueprint.read",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=False,
            sequential=True,
            handler=handlers["_run_chapter_settlement"],
            risk_level="low",
        ),
        ToolDefinition(
            name="propose_canon_from_settlement",
            description=(
                "Turn a fresh chapter continuity settlement's new_facts and resolved_threads into a "
                "reviewable canon proposal (story_changeset candidate) using explicit entity/thread matches. "
                "Never commits canon, never fabricates IDs; unmatched items are returned for the author. "
                "Refuses stale settlements with an explicit settlement_stale failure. Chapter/POV-scope protected."
            ),
            args_model=ProposeCanonFromSettlementArgs,
            category="story.propose",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=False,
            sequential=True,
            handler=handlers["_propose_canon_from_settlement"],
            risk_level="low",
        ),
        ToolDefinition(
            name="run_blind_reader_review",
            description=(
                "Run a five-channel blind-reader review (reader-sim) on strictly reader-scoped prose "
                "up to the current chapter. Input contains only the reader persona and sanitized chapter "
                "text from ChildMaterialScope(scope=reader); no blueprint, entity, settlement or future "
                "chapter text is included. Persists a blind_reader audit and info/warning findings that "
                "can be waived; never edits prose or canon. Returns explicit failure when provider fails."
            ),
            args_model=RunBlindReaderReviewArgs,
            category="story.review",
            access="propose",
            side_effects=("audit_write",),
            requires_approval=False,
            sequential=True,
            handler=handlers["_run_blind_reader_review"],
            risk_level="low",
        ),
        ToolDefinition(
            name="run_chapter_seam_review",
            description=(
                "Run an LLM chapter seam review across the boundary between the previous chapter tail "
                "and current chapter head (time, location, state/cognition, emotion/relationship). "
                "Never edits chapter prose; persists findings in story_audits/story_findings with "
                "waiver deduplication. Returns explicit failure status when the provider fails or is unavailable."
            ),
            args_model=RunChapterSeamReviewArgs,
            category="story.review",
            access="propose",
            side_effects=("audit_write",),
            requires_approval=False,
            sequential=True,
            handler=handlers["_run_chapter_seam_review"],
            risk_level="low",
        ),
        ToolDefinition(
            name="stage_blueprint_proposal",
            description=(
                "Stage a blueprint proposal for the author to review. It is saved as a *proposed* draft only: it "
                "does not become the adopted blueprint, does not change chapter goals or status, and does not "
                "touch the manuscript. Pass back the target fingerprints returned by read_blueprint; if the "
                "blueprint changed meanwhile the proposal is refused and must be re-read. Use scope_key "
                "'chapter:<id>' for chapter blueprints; never put per-chapter outlines into the book blueprint's "
                "structure. Confirm the target chapter before staging. "
                + BLUEPRINT_WRITING_GUIDANCE
            ),
            args_model=StageBlueprintProposalArgs,
            category="blueprint.propose",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=True,
            sequential=True,
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_blueprint_proposal'],
            risk_level="low",
        ),
        ToolDefinition(
            name="compile_scene_style",
            description=(
                "Compile the active scene-scoped style contract (merging book style_profile, chapter style_override, "
                "scene_beats inference, voice exemplars, contrast pairs, and full banned/isolated phrase lists). "
                "Read-only and POV-scope protected."
            ),
            args_model=CompileSceneStyleArgs,
            category="story.style",
            access="read",
            handler=handlers["_compile_scene_style"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="check_prose_style",
            description=(
                "Deterministically check draft prose or a chapter body against configured anti-AI phrases, "
                "reference proper noun leaks, statistical style signals (transition repetition, comma density, "
                "softener/adverb clustering), dialogue ratio, sentence rhythm alignment, and protected terms."
            ),
            args_model=CheckProseStyleArgs,
            category="story.style",
            access="read",
            handler=handlers["_check_prose_style"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="analyze_style_sample",
            description=(
                "Analyze sample prose or a disclosed chapter to extract objective sentence-length distribution, "
                "short-sentence ratio, dialogue ratio, style signals, and a suggested style_profile patch."
            ),
            args_model=AnalyzeStyleSampleArgs,
            category="story.style",
            access="read",
            handler=handlers["_analyze_style_sample"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="stage_style_profile",
            description=(
                "Stage a partial book style_profile/reference_isolation or chapter style_override proposal for "
                "author review without shuttling the full book synopsis/structure. Saved as proposed only; "
                "author adoption in the Blueprint workspace is still required."
            ),
            args_model=StageStyleProfileArgs,
            category="story.style.propose",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=True,
            sequential=True,
            preview=handlers["_preview_reviewed_action"],
            handler=handlers["_stage_style_profile"],
            risk_level="low",
        ),
    )
