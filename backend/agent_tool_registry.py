"""The single server-owned StoryIDE tool definition catalogue."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from .agent_tool_contracts import ToolDefinition, ToolHandler
from .agent_tool_schemas import (
    ApplyPatchArgs,
    ApplyStoryProposalsArgs,
    AskStoryDirectionArgs,
    AskUserQuestionArgs,
    CardSetDetailArgs,
    ChapterSemanticArgs,
    CommitDiffArgs,
    CommitListArgs,
    CreateAuditArgs,
    CreateCardSetArgs,
    CreateDeliveryArgs,
    RequestToolCapabilitiesArgs,
    CreateNarrativeRunArgs,
    CreateSettingRunArgs,
    ReadBlueprintArgs,
    StageBlueprintProposalArgs,
    DeliveryDetailArgs,
    DeliveryPreviewArgs,
    DiscardCardSetArgs,
    ForgetAgentMemoryArgs,
    GetAgentMemoryArgs,
    GitDiffArgs,
    GitStatusArgs,
    ListAuditsArgs,
    ListCardSetsArgs,
    ListChaptersArgs,
    ListDeliveriesArgs,
    ListDirectoryArgs,
    ListDraftCandidatesArgs,
    ListEntitiesArgs,
    ListFactsArgs,
    ListFindingsArgs,
    ListNarrativeRunsArgs,
    ListProposalsArgs,
    ListRelationshipsArgs,
    ListSettingCandidatesArgs,
    ListSkillsArgs,
    OpenStoryKnowledgeArgs,
    ListThreadsArgs,
    MaterialEntityArgs,
    MaterialSchemaArgs,
    ManageSkillArgs,
    NarrativeRunDetailArgs,
    OpenAgentHistoryArgs,
    PreviewStoryContextArgs,
    ProposeAgentMemoryArgs,
    ReadChapterArgs,
    ReadFileArgs,
    ReplaceStoryCardArgs,
    RunBashArgs,
    RunNarrativeArgs,
    SearchAgentMemoryArgs,
    SearchAgentHistoryArgs,
    SearchFilesArgs,
    SearchStoryArgs,
    SearchStoryContextArgs,
    SelectStoryCardArgs,
    StageChapterChangeArgs,
    StageDraftCandidateArgs,
    StageEntityChangeArgs,
    StageFactChangeArgs,
    StageMaterialChangeArgs,
    StageRelationshipChangeArgs,
    StageSemanticRefactorArgs,
    StageSettingCandidatesArgs,
    StageStoryChangeArgs,
    StageThreadChangeArgs,
    StoryIdArgs,
    StoryReferenceArgs,
    UpdateStoryCardArgs,
    ViewSkillArgs,
    WriteChapterArgs,
    WriteFileArgs,
    _NoArgs,
)


# Context and rule documents have larger output ceilings than CRUD results.
MAX_CONTEXT_TOOL_RESULT_CHARS = 80_000
MAX_STORY_RULES_TOOL_RESULT_CHARS = 80_000

_TOOL_SIDE_EFFECTS: dict[str, tuple[str, ...]] = {
    "manage_skill": ("project_skill_write",),
    "write_file": ("workspace_write",),
    "apply_patch": ("workspace_write",),
    "run_bash": ("external_process", "workspace_mutation"),
    "propose_agent_memory": ("candidate_write",),
    "forget_agent_memory": ("project_memory_write",),
    "write_chapter": ("document_write", "canon_write"),
    "manage_chapter": ("document_write", "canon_write"),
    "stage_entity_change": ("candidate_write",),
    "apply_story_proposals": ("canon_write",),
    "stage_relationship_change": ("candidate_write",),
    "stage_fact_change": ("candidate_write",),
    "stage_material_change": ("candidate_write",),
    "stage_thread_change": ("candidate_write",),
    "stage_chapter_change": ("candidate_write",),
    "refactor_story_semantics": ("document_write", "canon_write"),
    "stage_semantic_refactor": ("candidate_write",),
    "create_story_card_set": ("candidate_write",),
    "update_story_card": ("candidate_write",),
    "replace_story_card": ("candidate_write",),
    "select_story_card": ("candidate_write",),
    "discard_story_card_set": ("candidate_write",),
    "create_story_narrative_run": ("workflow_run",),
    "run_story_narrative": ("workflow_run", "candidate_write"),
    "create_story_setting_run": ("workflow_run",),
    "stage_story_draft_candidate": ("candidate_write",),
    "stage_story_setting_candidates": ("candidate_write",),
    "create_story_audit": ("audit_write",),
    "create_story_delivery": ("delivery_write",),
    "stage_story_change": ("candidate_write",),
    "stage_blueprint_proposal": ("candidate_write",),
}


def build_story_tool_catalog(handlers: Mapping[str, ToolHandler]) -> tuple[ToolDefinition, ...]:
    """Return the server-owned StoryIDE capability catalog for an agent session."""

    definitions: list[ToolDefinition] = []
    definitions.append(
        ToolDefinition(
            name="get_current_context",
            description="Read the bounded, traceable context for the current StoryIDE chapter.",
            args_model=_NoArgs,
            category="story.context",
            access="read",
            sequential=True,
            max_result_chars=MAX_CONTEXT_TOOL_RESULT_CHARS,
            handler=handlers['_get_current_context'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_agent_runtime",
            description="Inspect the bounded local Agent runtime, direct command runner, Git, and virtual-environment status.",
            args_model=_NoArgs,
            category="runtime.read",
            access="read",
            handler=handlers['_get_agent_runtime'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_skills",
            description=(
                "List available project-scoped Agent Skills using compact metadata. Full SKILL.md content "
                "is loaded only with view_skill when the workflow needs it."
            ),
            args_model=ListSkillsArgs,
            category="skills.catalog",
            access="read",
            handler=handlers['_list_skills'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="view_skill",
            description=(
                "Load one Agent Skill's SKILL.md or a bounded relative reference/template/script file. "
                "Skills provide procedure knowledge and do not grant tool permissions."
            ),
            args_model=ViewSkillArgs,
            category="skills.content",
            access="read",
            handler=handlers['_view_skill'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="manage_skill",
            description=(
                "Create, update, delete, or maintain a project Skill under .storyide/skills. "
                "Ask and auto modes require an explicit approval for this high-risk write; full mode uses the "
                "session grant. Scripts are stored but never auto-executed."
            ),
            args_model=ManageSkillArgs,
            category="skills.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=handlers['_preview_manage_skill'],
            handler=handlers['_manage_skill'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_directory",
            description="List visible files and directories inside the current project workspace.",
            args_model=ListDirectoryArgs,
            category="workspace.read",
            access="read",
            handler=handlers['_list_directory'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="read_file",
            description="Read bounded UTF-8 text from a file inside the current project workspace.",
            args_model=ReadFileArgs,
            category="workspace.read",
            access="read",
            handler=handlers['_read_file'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="search_files",
            description="Search text in matching files inside the current project workspace.",
            args_model=SearchFilesArgs,
            category="workspace.read",
            access="read",
            handler=handlers['_search_files'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="write_file",
            description=(
                "Write UTF-8 text inside the project workspace. This is a mutating tool and "
                "shows a concrete preview in ask mode and follows the current authorization grant in auto/full modes."
            ),
            args_model=WriteFileArgs,
            category="workspace.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_write_file'],
            handler=handlers['_write_file'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="apply_patch",
            description=(
                "Apply one exact text patch inside the project workspace. This is a mutating tool, "
                "checks the expected file hash when supplied, and follows the current authorization grant."
            ),
            args_model=ApplyPatchArgs,
            category="workspace.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_apply_patch'],
            handler=handlers['_apply_patch'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="run_bash",
            description=(
                "Run one bounded, allowlisted argv command in the project workspace without shell "
                "composition, using a clean environment. Ask/auto modes require explicit approval; full mode "
                "uses the session grant while retaining the command allowlist."
            ),
            args_model=RunBashArgs,
            category="workspace.command",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            sequential=True,
            risk_level="high",
            preview=handlers['_preview_run_bash'],
            handler=handlers['_run_bash'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="git_status",
            description="Read Git status for the current project workspace when it is a repository.",
            args_model=GitStatusArgs,
            category="workspace.git",
            access="read",
            handler=handlers['_git_status'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="git_diff",
            description="Read the bounded working or staged Git diff for the current workspace.",
            args_model=GitDiffArgs,
            category="workspace.git",
            access="read",
            handler=handlers['_git_diff'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="search_story",
            description="Search entities, chapters, facts, and story threads in the current project.",
            args_model=SearchStoryArgs,
            category="story.read",
            access="read",
            handler=handlers['_search_story'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_project",
            description="Read metadata for the current StoryIDE project.",
            args_model=_NoArgs,
            category="story.project",
            access="read",
            handler=handlers['_get_story_project'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_rules",
            description="Read the four author-facing StoryIDE rule documents and their status.",
            args_model=_NoArgs,
            category="story.rules",
            access="read",
            max_result_chars=MAX_STORY_RULES_TOOL_RESULT_CHARS,
            handler=handlers['_get_story_rules'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="search_story_context",
            description="Search project notes, structured story state, graph evidence, and backlinks with traceable retrieval metadata.",
            args_model=SearchStoryContextArgs,
            category="story.context",
            access="read",
            handler=handlers['_search_story_context'],
            max_result_chars=28_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="open_story_knowledge",
            description=(
                "Open one bounded mounted note excerpt using the source fingerprint and knowledge generation "
                "returned by search_story_context. The current POV policy is rechecked before any prose is returned."
            ),
            args_model=OpenStoryKnowledgeArgs,
            category="story.context",
            access="read",
            handler=handlers['_open_story_knowledge'],
            max_result_chars=12_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="search_agent_memory",
            description=(
                "Search this project's Agent-level working Markdown and author-confirmed long-term memory. "
                "Memory is low-trust guidance, never story canon, and is isolated to the current project Agent."
            ),
            args_model=SearchAgentMemoryArgs,
            category="agent.memory",
            access="read",
            handler=handlers['_search_agent_memory'],
            max_result_chars=24_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="search_agent_history",
            description=(
                "Search bounded, project-local prior user and assistant messages by exact lexical match. "
                "Results are conversation references, not story facts; the current POV policy is rechecked at use time."
            ),
            args_model=SearchAgentHistoryArgs,
            category="agent.history",
            access="read",
            handler=handlers['_search_agent_history'],
            max_result_chars=20_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="open_agent_history",
            description=(
                "Open one bounded historical user or assistant message by project-local session and turn id, "
                "after rechecking the current POV policy."
            ),
            args_model=OpenAgentHistoryArgs,
            category="agent.history",
            access="read",
            handler=handlers['_open_agent_history'],
            max_result_chars=12_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_agent_memory",
            description="Read one bounded long-term Agent memory item from the current project.",
            args_model=GetAgentMemoryArgs,
            category="agent.memory",
            access="read",
            handler=handlers['_get_agent_memory'],
            max_result_chars=12_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="propose_agent_memory",
            description=(
                "Propose a project-Agent long-term memory item from the current work. "
                "It remains a candidate until the author confirms it and never changes story canon."
            ),
            args_model=ProposeAgentMemoryArgs,
            category="agent.memory",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_propose_agent_memory'],
            handler=handlers['_propose_agent_memory'],
            max_result_chars=12_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="forget_agent_memory",
            description=(
                "Forget one project-Agent long-term memory item after checking its revision. "
                "Ask mode requires approval; auto/full follow their session authorization grant."
            ),
            args_model=ForgetAgentMemoryArgs,
            category="agent.memory",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_forget_agent_memory'],
            handler=handlers['_forget_agent_memory'],
            max_result_chars=12_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="preview_story_context",
            description="Build a bounded context bundle with source manifest, fingerprint, budget, and model input for the current project.",
            args_model=PreviewStoryContextArgs,
            category="story.context",
            access="read",
            handler=handlers['_preview_story_context'],
            max_result_chars=32_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="analyze_chapter_semantics",
            description="Analyze chapter links, symbols, unresolved references, and semantic diagnostics without modifying the chapter.",
            args_model=ChapterSemanticArgs,
            category="story.semantics",
            access="read",
            handler=handlers['_analyze_chapter_semantics'],
            max_result_chars=28_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="find_story_semantic_references",
            description="Find bounded, source-located references to one entity across the current project's chapters.",
            args_model=StoryReferenceArgs,
            category="story.semantics",
            access="read",
            handler=handlers['_find_story_semantic_references'],
            max_result_chars=20_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_audits",
            description="List deterministic story audits and their review status for the current project.",
            args_model=ListAuditsArgs,
            category="story.review",
            access="read",
            handler=handlers['_list_story_audits'],
            max_result_chars=20_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_findings",
            description="List bounded audit findings with severity, source, and current status.",
            args_model=ListFindingsArgs,
            category="story.review",
            access="read",
            handler=handlers['_list_story_findings'],
            max_result_chars=20_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_commits",
            description="Read recent Story Commit history without creating or restoring a commit.",
            args_model=CommitListArgs,
            category="story.history",
            access="read",
            handler=handlers['_list_story_commits'],
            max_result_chars=20_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="diff_story_commit",
            description="Read a bounded diff between Story Commit revisions without restoring either revision.",
            args_model=CommitDiffArgs,
            category="story.history",
            access="read",
            handler=handlers['_diff_story_commit'],
            max_result_chars=24_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_chapters",
            description="List chapters in the current project, optionally filtered by status.",
            args_model=ListChaptersArgs,
            category="story.chapters",
            access="read",
            handler=handlers['_list_story_chapters'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_entities",
            description="List project entities by kind, status, or name/summary query.",
            args_model=ListEntitiesArgs,
            category="story.entities",
            access="read",
            handler=handlers['_list_story_entities'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_entity",
            description="Read one project-scoped entity by stable ID.",
            args_model=StoryIdArgs,
            category="story.entities",
            access="read",
            handler=handlers['_get_story_entity'],
        )
    )
    definitions.extend(
        (
            ToolDefinition(
                name="get_material_schema",
                description=(
                    "Read the stable IDs, labels, types, limits, and proposal eligibility of preset profile fields "
                    "for an existing model-eligible material by entity_id, or by kind when preparing a new entity. "
                    "Author-defined schemas and extensions are excluded."
                ),
                args_model=MaterialSchemaArgs,
                category="story.materials",
                access="read",
                handler=handlers["_get_material_schema"],
            ),
            ToolDefinition(
                name="get_material_detail",
                description=(
                    "Read one model-eligible built-in material and its preset profile values by stable entity ID. "
                    "Author-only materials and extension values are unavailable."
                ),
                args_model=MaterialEntityArgs,
                category="story.materials",
                access="read",
                handler=handlers["_get_material_detail"],
                max_result_chars=16_000,
            ),
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_relationships",
            description="List project relationships with optional endpoint, type, and status filters.",
            args_model=ListRelationshipsArgs,
            category="story.relationships",
            access="read",
            handler=handlers['_list_story_relationships'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_relation_types",
            description=(
                "List the canonical relationship type IDs, directions, endpoint kinds, and author-facing aliases. "
                "Call this before stage_relationship_change and pass the returned id (for example spouse or parent_child), "
                "not a translated label."
            ),
            args_model=_NoArgs,
            category="story.relationships",
            access="read",
            handler=handlers['_list_story_relation_types'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_relationship",
            description="Read one project-scoped relationship by stable ID.",
            args_model=StoryIdArgs,
            category="story.relationships",
            access="read",
            handler=handlers['_get_story_relationship'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_facts",
            description="List canonical project facts with optional entity, predicate, and status filters.",
            args_model=ListFactsArgs,
            category="story.facts",
            access="read",
            handler=handlers['_list_story_facts'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_fact",
            description="Read one project-scoped fact by stable ID.",
            args_model=StoryIdArgs,
            category="story.facts",
            access="read",
            handler=handlers['_get_story_fact'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_threads",
            description="List story lines and unresolved threads in the current project.",
            args_model=ListThreadsArgs,
            category="story.threads",
            access="read",
            handler=handlers['_list_story_threads'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_thread",
            description="Read one project-scoped story thread by stable ID.",
            args_model=StoryIdArgs,
            category="story.threads",
            access="read",
            handler=handlers['_get_story_thread'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_graph",
            description="Read a bounded node and edge graph of the current story state.",
            args_model=_NoArgs,
            category="story.graph",
            access="read",
            handler=handlers['_get_story_graph'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_diagnostics",
            description="Run deterministic continuity and relationship diagnostics without a model.",
            args_model=_NoArgs,
            category="story.diagnostics",
            access="read",
            handler=handlers['_list_story_diagnostics'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_pending_proposals",
            description="Read staged candidate records without applying them.",
            args_model=ListProposalsArgs,
            category="story.proposals",
            access="read",
            handler=handlers['_list_pending_proposals'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="apply_story_proposals",
            description=(
                "Apply exact pending entity, material-profile, relationship, fact, or story-thread proposals created in this conversation. "
                "This tool is available only when the author's current message explicitly approves/adopts the proposals; "
                "that chat decision is the authorization, so do not ask for a second approval. It validates each proposal "
                "and records a Story Commit. For character, world, place, and other structured material profiles, "
                "apply the pending material proposal here after explicit approval. Never use it for drafts, outlines, "
                "blueprints, or directions."
            ),
            args_model=ApplyStoryProposalsArgs,
            category="story.materials.apply",
            access="author_action",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers["_preview_apply_story_proposals"],
            handler=handlers["_apply_story_proposals"],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_card_sets",
            description="Legacy compatibility read for historical static card sets; not part of the Agent-first writing flow.",
            args_model=ListCardSetsArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=handlers['_list_story_card_sets'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_card_set",
            description="Legacy compatibility read for one historical static card set; not part of the Agent-first writing flow.",
            args_model=CardSetDetailArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=handlers['_get_story_card_set'],
            max_result_chars=24_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_narrative_runs",
            description="Read narrative director runs and their explicit job status.",
            args_model=ListNarrativeRunsArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_list_story_narrative_runs'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_narrative_run",
            description="Read one narrative or setting run and its explicit durable job status.",
            args_model=NarrativeRunDetailArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_get_story_narrative_run'],
            max_result_chars=24_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_setting_candidates",
            description="Read staged setting candidates without applying them to canon.",
            args_model=ListSettingCandidatesArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_list_story_setting_candidates'],
            max_result_chars=24_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_draft_candidates",
            description="Legacy compatibility read for historical draft candidates; the Agent-first flow writes chapters through write_chapter.",
            args_model=ListDraftCandidatesArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=handlers['_list_story_draft_candidates'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="list_story_deliveries",
            description="Read previously created delivery artifacts without creating a new export.",
            args_model=ListDeliveriesArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_list_story_deliveries'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="get_story_delivery",
            description="Read one generated delivery artifact's manifest and preflight metadata without downloading it.",
            args_model=DeliveryDetailArgs,
            category="story.delivery",
            access="read",
            handler=handlers['_get_story_delivery'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="preview_story_delivery",
            description="Run delivery preflight and return blocking issues, chapter order, and manifest without creating an artifact.",
            args_model=DeliveryPreviewArgs,
            category="story.delivery",
            access="read",
            handler=handlers['_preview_story_delivery'],
            max_result_chars=28_000,
        )
    )
    definitions.append(
        ToolDefinition(
            name="read_chapter",
            description="Read the current chapter document when the author asks about its prose.",
            args_model=ReadChapterArgs,
            category="story.read",
            access="read",
            handler=handlers['_read_chapter'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="write_chapter",
            description=(
                "Write complete Markdown content to a chapter's canonical document after the author has explicitly "
                "authorized this tool. The revision is checked and the write records a Story Commit; do not stage a "
                "separate draft candidate."
            ),
            args_model=WriteChapterArgs,
            category="story.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_write_chapter'],
            handler=handlers['_write_chapter'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="manage_chapter",
            description=(
                "Create, update, or archive a chapter's metadata and optional Markdown through the author-approved "
                "chapter lifecycle path. The operation records a concrete before/after preview and one Story Commit; "
                "archiving is reversible and permanent deletion is intentionally unavailable to the Agent."
            ),
            args_model=StageChapterChangeArgs,
            category="story.chapters",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_chapter_change'],
            auto_commit_on_approval=True,
        )
    )
    for definition in (
        ToolDefinition(
            name="stage_entity_change",
            description=(
                "Stage a typed entity-change candidate for author review. When creating a character, world, place, "
                "organization, faction, world-rule, object, or term with structured archive fields, first read "
                "get_material_schema(kind), put those values in profile using its builtin:<field> IDs, and keep "
                "summary as a short overview. Existing entity profiles use stage_material_change. A proposal only "
                "writes after the author explicitly approves it in the conversation and it is applied with "
                "apply_story_proposals."
            ),
            args_model=StageEntityChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_entity_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="stage_relationship_change",
            description="Stage a validated relationship candidate after author approval; canon remains unchanged until separate adoption.",
            args_model=StageRelationshipChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_relationship_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="stage_fact_change",
            description="Stage a validated fact candidate after author approval; canon remains unchanged until separate adoption.",
            args_model=StageFactChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_fact_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="stage_material_change",
            description=(
                "Stage a bounded candidate change to one model-eligible built-in material (name, summary, "
                "preset profile fields, or new field suggestions). For character, world, place, organization, "
                "world-rule, object, and term dossiers, read get_material_schema and get_material_detail first, "
                "then put structured values in changes.profile using the returned builtin:<field> IDs; summary "
                "is only the short overview. This creates a pending candidate. When the author explicitly approves "
                "it in the conversation, apply it with apply_story_proposals so the existing profile is updated and "
                "recorded in a Story Commit."
            ),
            args_model=StageMaterialChangeArgs,
            category="story.propose",
            access="propose",
            sequential=True,
            risk_level="low",
            handler=handlers['_stage_material_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="stage_thread_change",
            description="Stage a validated story-thread candidate after author approval; canon remains unchanged until separate adoption.",
            args_model=StageThreadChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_thread_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="stage_chapter_change",
            description=(
                "Legacy compatibility adapter for historical chapter proposals. It is not exposed to the Agent; "
                "use write_chapter for complete chapter Markdown so authorization is the only write gate."
            ),
            args_model=StageChapterChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_chapter_change'],
        ),
        ToolDefinition(
            name="refactor_story_semantics",
            description=(
                "Create and, after author approval, apply a fingerprint-bound semantic entity-reference refactor "
                "to a chapter revision. The preview lists the exact matched changes and the result records a Story Commit."
            ),
            args_model=StageSemanticRefactorArgs,
            category="story.propose",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_semantic_refactor'],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="stage_semantic_refactor",
            description="Create a fingerprint-bound semantic refactor proposal; it never changes chapter text directly.",
            args_model=StageSemanticRefactorArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_semantic_refactor'],
        ),
        ToolDefinition(
            name="create_story_card_set",
            description="Legacy compatibility API for static card sets; the Agent should use ask_story_direction for chapter direction.",
            args_model=CreateCardSetArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_card_set'],
        ),
        ToolDefinition(
            name="update_story_card",
            description="Lock or annotate one narrative card after author approval.",
            args_model=UpdateStoryCardArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="low",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_update_story_card'],
        ),
        ToolDefinition(
            name="replace_story_card",
            description="Replace one unlocked narrative card after author approval.",
            args_model=ReplaceStoryCardArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_replace_story_card'],
        ),
        ToolDefinition(
            name="select_story_card",
            description="Select one narrative card for a revision-bound workflow after author approval.",
            args_model=SelectStoryCardArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_select_story_card'],
        ),
        ToolDefinition(
            name="discard_story_card_set",
            description="Discard a narrative card set after author approval.",
            args_model=DiscardCardSetArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_discard_story_card_set'],
        ),
        ToolDefinition(
            name="create_story_narrative_run",
            description="Queue a durable direction/outline/draft/check run after author approval; the Agent does not execute a nested provider call. Legacy card references are optional and only valid when an author supplied them explicitly.",
            args_model=CreateNarrativeRunArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_narrative_run'],
        ),
        ToolDefinition(
            name="run_story_narrative",
            description=(
                "Execute one queued narrative run through the durable StoryIDE worker after author approval. "
                "The worker records succeeded, failed, or unknown outcomes; this tool never writes chapter canon."
            ),
            args_model=RunNarrativeArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=handlers['_preview_run_story_narrative'],
            handler=handlers['_run_story_narrative'],
        ),
        ToolDefinition(
            name="create_story_setting_run",
            description="Queue a durable setting-generation run after author approval; canon remains untouched.",
            args_model=CreateSettingRunArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_setting_run'],
        ),
        ToolDefinition(
            name="stage_story_draft_candidate",
            description="Legacy compatibility action for historical draft candidates; use write_chapter for new Agent-generated chapter content.",
            args_model=StageDraftCandidateArgs,
            category="story.narrative",
            access="propose",
            model_visible=False,
            legacy=True,
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_story_draft_candidate'],
        ),
        ToolDefinition(
            name="stage_story_setting_candidates",
            description="Stage setting output from an existing durable run as reviewable candidates; it never applies canon.",
            args_model=StageSettingCandidatesArgs,
            category="story.narrative",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_story_setting_candidates'],
        ),
        ToolDefinition(
            name="create_story_audit",
            description="Run deterministic continuity rules and persist an audit after author approval.",
            args_model=CreateAuditArgs,
            category="story.review",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_audit'],
        ),
        ToolDefinition(
            name="create_story_delivery",
            description="Create a validated delivery artifact after author approval; it does not modify canon.",
            args_model=CreateDeliveryArgs,
            category="story.delivery",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_delivery'],
        ),
    ):
        definitions.append(definition)
    definitions.append(
        ToolDefinition(
            name="stage_story_change",
            description=(
                "Legacy compatibility adapter for the retired generic proposal path. It is not exposed to the "
                "Agent; use the typed authorized StoryIDE tools instead."
            ),
            args_model=StageStoryChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            risk_level="medium",
            preview=handlers['_preview_stage_story_change'],
            handler=handlers['_stage_story_change'],
        )
    )
    definitions.append(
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
        )
    )
    definitions.append(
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
        )
    )
    definitions.append(
        ToolDefinition(
            name="ask_user_question",
            description="Ask the author one blocking question before continuing the task.",
            args_model=AskUserQuestionArgs,
            category="conversation.question",
            access="read",
            handler=handlers['_ask_user_question'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="request_tool_capabilities",
            description=(
                "Request declarations for one to three named capability groups needed by the author's current task. "
                "This only queues eligible tool schemas for the next completed-batch boundary; it does not execute "
                "tools, authorize writes, or change the author's requested phase."
            ),
            args_model=RequestToolCapabilitiesArgs,
            category="conversation.question.discovery",
            access="read",
            sequential=True,
            max_result_chars=1_600,
            handler=handlers['_request_tool_capabilities'],
        )
    )
    # 蓝图（B09）：读当前规划 + 暂存提案。目录里**没有** adopt 工具：采用只属于作者。
    definitions.append(
        ToolDefinition(
            name="read_blueprint",
            description=(
                "Read the current blueprint (full book, or the chapter this task is bound to) and return the "
                "server-owned target fingerprints needed before staging a proposal. Read-only: it never adopts "
                "a version and never writes prose."
            ),
            args_model=ReadBlueprintArgs,
            category="blueprint.read",
            access="read",
            handler=handlers['_read_blueprint'],
        )
    )
    definitions.append(
        ToolDefinition(
            name="stage_blueprint_proposal",
            description=(
                "Stage a blueprint proposal for the author to review. It is saved as a *proposed* draft only: it "
                "does not become the adopted blueprint, does not change chapter goals or status, and does not "
                "touch the manuscript. Pass back the target fingerprints returned by read_blueprint; if the "
                "blueprint changed meanwhile the proposal is refused and must be re-read."
            ),
            args_model=StageBlueprintProposalArgs,
            category="blueprint.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_blueprint_proposal'],
            risk_level="low",
        )
    )
    return tuple(
        replace(definition, side_effects=_TOOL_SIDE_EFFECTS.get(definition.name, ()))
        for definition in definitions
    )
