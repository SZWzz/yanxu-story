"""Story knowledge, memory, materials, proposals and narrative queries."""

from __future__ import annotations

from collections.abc import Mapping

from .agent_tool_contracts import ToolDefinition, ToolHandler
from .agent_tool_schemas import (
    AnalyzeStoryChangeArgs,
    ApplyStoryProposalsArgs,
    CardSetDetailArgs,
    ChapterSemanticArgs,
    CommitDiffArgs,
    CommitListArgs,
    CreateMaterialExtensionFieldArgs,
    CreateStoryRelationTypeArgs,
    DeliveryDetailArgs,
    DeliveryPreviewArgs,
    EntityResourcesArgs,
    ForgetAgentMemoryArgs,
    GetAgentMemoryArgs,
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
    MaterialExtensionPropertiesArgs,
    MaterialSchemaArgs,
    NarrativeRunDetailArgs,
    OpenAgentHistoryArgs,
    OpenStoryKnowledgeArgs,
    PreviewStoryContextArgs,
    ProposeAgentMemoryArgs,
    QueryStoryStateArgs,
    ReadMaterialStateAtPositionArgs,
    RejectStoryProposalsArgs,
    SearchAgentHistoryArgs,
    SearchAgentMemoryArgs,
    SearchStoryArgs,
    SearchStoryContextArgs,
    StageStoryChangesetArgs,
    StoryIdArgs,
    StoryReferenceArgs,
    TraceStoryEvidenceArgs,
    ValidateStoryChangesetArgs,
    _NoArgs,
)

MAX_STORY_RULES_TOOL_RESULT_CHARS = 80_000


def story_tools(handlers: Mapping[str, ToolHandler]) -> tuple[ToolDefinition, ...]:
    return (
        ToolDefinition(
            name="search_story",
            description="Search entities, chapters, facts, and story threads in the current project.",
            args_model=SearchStoryArgs,
            category="story.read",
            access="read",
            handler=handlers['_search_story'],
        ),
        ToolDefinition(
            name="get_story_project",
            description="Read metadata for the current Yanxu project.",
            args_model=_NoArgs,
            category="story.project",
            access="read",
            handler=handlers['_get_story_project'],
        ),
        ToolDefinition(
            name="get_story_rules",
            description="Read the author-facing Yanxu rule documents and status; optionally filter by modules.",
            args_model=GetStoryRulesArgs,
            category="story.rules",
            access="read",
            max_result_chars=MAX_STORY_RULES_TOOL_RESULT_CHARS,
            handler=handlers['_get_story_rules'],
        ),
        ToolDefinition(
            name="search_story_context",
            description="Search project notes, structured story state, graph evidence, and backlinks with traceable retrieval metadata.",
            args_model=SearchStoryContextArgs,
            category="story.context",
            access="read",
            handler=handlers['_search_story_context'],
            max_result_chars=28_000,
        ),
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
        ),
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
        ),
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
        ),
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
        ),
        ToolDefinition(
            name="get_agent_memory",
            description="Read one bounded long-term Agent memory item from the current project.",
            args_model=GetAgentMemoryArgs,
            category="agent.memory",
            access="read",
            handler=handlers['_get_agent_memory'],
            max_result_chars=12_000,
        ),
        ToolDefinition(
            name="propose_agent_memory",
            description=(
                "Propose a project-Agent long-term memory item from the current work. "
                "It remains a candidate until the author confirms it and never changes story canon."
            ),
            args_model=ProposeAgentMemoryArgs,
            category="agent.memory",
            access="mutate",
            side_effects=("candidate_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_propose_agent_memory'],
            handler=handlers['_propose_agent_memory'],
            max_result_chars=12_000,
        ),
        ToolDefinition(
            name="forget_agent_memory",
            description=(
                "Forget one project-Agent long-term memory item after checking its revision. "
                "Ask mode requires approval; auto/full follow their session authorization grant."
            ),
            args_model=ForgetAgentMemoryArgs,
            category="agent.memory",
            access="mutate",
            side_effects=("project_memory_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_forget_agent_memory'],
            handler=handlers['_forget_agent_memory'],
            max_result_chars=12_000,
        ),
        ToolDefinition(
            name="preview_story_context",
            description="Build a bounded context bundle with source manifest, fingerprint, budget, and model input for the current project.",
            args_model=PreviewStoryContextArgs,
            category="story.context",
            access="read",
            handler=handlers['_preview_story_context'],
            max_result_chars=32_000,
        ),
        ToolDefinition(
            name="analyze_chapter_semantics",
            description="Analyze chapter links, symbols, unresolved references, and semantic diagnostics without modifying the chapter.",
            args_model=ChapterSemanticArgs,
            category="story.semantics",
            access="read",
            handler=handlers['_analyze_chapter_semantics'],
            max_result_chars=28_000,
        ),
        ToolDefinition(
            name="find_story_semantic_references",
            description="Find bounded, source-located references to one entity across the current project's chapters.",
            args_model=StoryReferenceArgs,
            category="story.semantics",
            access="read",
            handler=handlers['_find_story_semantic_references'],
            max_result_chars=20_000,
        ),
        ToolDefinition(
            name="list_story_audits",
            description="List deterministic story audits and their review status for the current project.",
            args_model=ListAuditsArgs,
            category="story.review",
            access="read",
            handler=handlers['_list_story_audits'],
            max_result_chars=20_000,
        ),
        ToolDefinition(
            name="list_story_findings",
            description="List bounded audit findings with severity, source, and current status.",
            args_model=ListFindingsArgs,
            category="story.review",
            access="read",
            handler=handlers['_list_story_findings'],
            max_result_chars=20_000,
        ),
        ToolDefinition(
            name="list_story_commits",
            description="Read recent Story Commit history without creating or restoring a commit.",
            args_model=CommitListArgs,
            category="story.history",
            access="read",
            handler=handlers['_list_story_commits'],
            max_result_chars=20_000,
        ),
        ToolDefinition(
            name="diff_story_commit",
            description="Read a bounded diff between Story Commit revisions without restoring either revision.",
            args_model=CommitDiffArgs,
            category="story.history",
            access="read",
            handler=handlers['_diff_story_commit'],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="list_story_chapters",
            description="List chapters in the current project, optionally filtered by status.",
            args_model=ListChaptersArgs,
            category="story.chapters",
            access="read",
            handler=handlers['_list_story_chapters'],
            max_result_chars=48_000,
        ),
        ToolDefinition(
            name="list_story_entities",
            description="List project entities by kind, status, or name/summary query.",
            args_model=ListEntitiesArgs,
            category="story.entities",
            access="read",
            handler=handlers['_list_story_entities'],
            max_result_chars=48_000,
        ),
        ToolDefinition(
            name="get_story_entity",
            description="Read one project-scoped entity by stable ID.",
            args_model=StoryIdArgs,
            category="story.entities",
            access="read",
            handler=handlers['_get_story_entity'],
        ),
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
                "Read one model-eligible material and its built-in preset profile by stable entity ID. "
                "Use get_material_extension_properties for project-defined extension fields and values."
            ),
            args_model=MaterialEntityArgs,
            category="story.materials",
            access="read",
            handler=handlers["_get_material_detail"],
            max_result_chars=16_000,
        ),
        ToolDefinition(
            name="get_entity_resources",
            description=(
                "Read an entity's dynamic resource ledger (items, weapons, injuries, consumables, assets, and statuses) "
                "including chapter delta history and pending resource proposals. Pass optional up_to_chapter_id to inspect "
                "holdings as of a specific chapter."
            ),
            args_model=EntityResourcesArgs,
            category="story.materials",
            access="read",
            handler=handlers["_get_entity_resources"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="get_material_extension_properties",
            description=(
                "Read applicable project-defined extension property definitions and current values for one model-visible material. "
            "Returns stable field IDs, labels, value types, scope, choice options, visible reference IDs, and values; "
            "out-of-scope reference values are withheld. Pass field_ids to read a bounded subset. "
                "Read this before writing custom values or creating a field."
            ),
            args_model=MaterialExtensionPropertiesArgs,
            category="story.materials",
            access="read",
            handler=handlers["_get_material_extension_properties"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="get_story_time_model",
            description=(
                "Read the project-wide fictional calendar, era, smallest unit, declared time conventions, "
                "and registered story positions. Labels and chapter numbers are not treated as an ordering "
                "unless explicit precedence links say so. Read this before creating or changing time positions."
            ),
            args_model=_NoArgs,
            category="story.materials",
            access="read",
            handler=handlers["_read_story_time_model"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="get_material_state_at_position",
            description=(
                "Read a material's built-in and extension field values at one explicit story position. "
                "Unknown or incomparable history is reported as unknown/conflict; the current unanchored "
                "value is shown separately and must not be presented as historical fact."
            ),
            args_model=ReadMaterialStateAtPositionArgs,
            category="story.materials",
            access="read",
            handler=handlers["_read_material_state_at_position"],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="query_story_state",
            description=(
                "Query one bounded, unified story-state view across canonical material, the queried character's "
                "active cognitions, reader disclosures, and pending author proposals. The current story and POV "
                "scope come from the server; omit position_id to receive an explicitly unanchored projection."
            ),
            args_model=QueryStoryStateArgs,
            category="story.materials",
            access="read",
            handler=handlers["_query_story_state"],
            max_result_chars=65_536,
        ),
        ToolDefinition(
            name="trace_story_evidence",
            description=(
                "Recheck one supplied, bounded evidence reference against the current registered chapter revision, "
                "content hash, location, and server-resolved visibility scope. Hidden source identity and text are withheld."
            ),
            args_model=TraceStoryEvidenceArgs,
            category="story.evidence",
            access="read",
            handler=handlers["_trace_story_evidence"],
            max_result_chars=12_000,
        ),
        ToolDefinition(
            name="analyze_story_change",
            description=(
                "Trace bounded explicit references from one story record. It reports coverage and required updates "
                "separately; semantic inference is not evaluated and no record is changed."
            ),
            args_model=AnalyzeStoryChangeArgs,
            category="story.impact",
            access="read",
            handler=handlers["_analyze_story_change"],
            max_result_chars=48_000,
        ),
        ToolDefinition(
            name="validate_story_changeset",
            description=(
                "Revalidate one pending story changeset against current source, read-set, project, and the server-resolved "
                "scope that staged it. Validation does not approve or apply the proposal."
            ),
            args_model=ValidateStoryChangesetArgs,
            category="story.propose",
            access="read",
            handler=handlers["_validate_story_changeset"],
            max_result_chars=65_536,
        ),
        ToolDefinition(
            name="stage_story_changeset",
            description=(
                "Validate and stage up to 16 explicit allow-listed story actions as one reviewable candidate. "
                "Supports `type='record_resource_delta'` (with `action_id`, `entity_id`, `name`, `category`: item|weapon|injury|consumable|asset, "
                "`value_after`, `status_badge`: holding|limited|depleted|active|recovered, optional `chapter_id`/`note`) in addition to state/cognition/fact/relation actions. "
                "The server records intent as candidate; this tool never changes canon or grants approval. "
                "Use apply_story_proposals only after the author explicitly adopts this exact proposal."
            ),
            args_model=StageStoryChangesetArgs,
            category="story.propose",
            access="propose",
            side_effects=("candidate_write",),
            sequential=True,
            handler=handlers["_stage_story_changeset"],
            max_result_chars=12_000,
        ),
        ToolDefinition(
            name="list_story_relationships",
            description="List project relationships with optional endpoint, type, and status filters.",
            args_model=ListRelationshipsArgs,
            category="story.relationships",
            access="read",
            handler=handlers['_list_story_relationships'],
            max_result_chars=48_000,
        ),
        ToolDefinition(
            name="list_story_relation_types",
            description=(
                "List built-in and current-project custom relationship type IDs, directions, endpoint kinds, aliases, and active state. "
                "Call this before creating a relationship or a new type; reuse an equivalent existing type and pass its returned id, "
                "not a translated label. Do not use inactive types for new relationships."
            ),
            args_model=_NoArgs,
            category="story.relationships",
            access="read",
            handler=handlers['_list_story_relation_types'],
        ),
        ToolDefinition(
            name="create_story_relation_type",
            description=(
                "Create one project-scoped custom relationship type needed for the author's relationship maintenance request, "
                "including organizing, completing, creating, or updating relationships. The author need not separately ask for a new type. "
                "Read list_story_relation_types first and reuse an equivalent existing type instead of creating a duplicate. "
                "Choose directed for one-way relationships and symmetric for mutual relationships; empty endpoint-kind lists mean unrestricted. "
                "Ask mode previews and approves the definition; auto/full use the existing session grant. "
                "Never create types for read-only analysis or candidate-only work. After creation, use the returned id with "
                "write_relationship_change to complete the same authorized request, and report newly created types."
            ),
            args_model=CreateStoryRelationTypeArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("schema_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_create_story_relation_type'],
            handler=handlers['_create_story_relation_type'],
        ),
        ToolDefinition(
            name="create_material_extension_field",
            description=(
                "Create one project-scoped extension property for a model-visible material. Read its current extension fields first; "
                "reuse an equivalent field instead of creating a duplicate. By default the field is shared by the material type; "
                "choose entity scope only when the property is unique to this entry. Field definitions are a separate high-risk "
                "schema change and show their exact definition before authorization. Supported value types are text, long_text, "
                "number, choice (include its option labels), and reference (write a visible project entity ID). After creation, "
                "read the returned field ID and write values with write_material_change only when the author asks for the data change."
            ),
            args_model=CreateMaterialExtensionFieldArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("schema_write",),
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=handlers["_preview_create_material_extension_field"],
            handler=handlers["_create_material_extension_field"],
        ),
        ToolDefinition(
            name="get_story_relationship",
            description="Read one project-scoped relationship by stable ID.",
            args_model=StoryIdArgs,
            category="story.relationships",
            access="read",
            handler=handlers['_get_story_relationship'],
        ),
        ToolDefinition(
            name="list_story_facts",
            description="List canonical project facts with optional entity, predicate, and status filters.",
            args_model=ListFactsArgs,
            category="story.facts",
            access="read",
            handler=handlers['_list_story_facts'],
            max_result_chars=48_000,
        ),
        ToolDefinition(
            name="get_story_fact",
            description="Read one project-scoped fact by stable ID.",
            args_model=StoryIdArgs,
            category="story.facts",
            access="read",
            handler=handlers['_get_story_fact'],
        ),
        ToolDefinition(
            name="list_story_threads",
            description="List story lines and unresolved threads in the current project.",
            args_model=ListThreadsArgs,
            category="story.threads",
            access="read",
            handler=handlers['_list_story_threads'],
            max_result_chars=48_000,
        ),
        ToolDefinition(
            name="get_story_thread",
            description="Read one project-scoped story thread by stable ID.",
            args_model=StoryIdArgs,
            category="story.threads",
            access="read",
            handler=handlers['_get_story_thread'],
        ),
        ToolDefinition(
            name="get_story_graph",
            description="Read a bounded node and edge graph of the current story state.",
            args_model=_NoArgs,
            category="story.graph",
            access="read",
            handler=handlers['_get_story_graph'],
        ),
        ToolDefinition(
            name="list_story_diagnostics",
            description="Run deterministic continuity and relationship diagnostics without a model.",
            args_model=_NoArgs,
            category="story.diagnostics",
            access="read",
            handler=handlers['_list_story_diagnostics'],
        ),
        ToolDefinition(
            name="list_pending_proposals",
            description=(
                "Read pending staged story-material proposals in the current author-visible scope without applying them. "
                "Use exact IDs with apply_story_proposals only when the author's current message explicitly approves/adopts them; "
                "use reject_story_proposals for exact visible story-material IDs when the current message explicitly asks to reject/discard them. "
                "Rejection changes proposal status only and never writes canon. "
                "An empty result means there are no visible pending proposals; never invent an ID. If exact IDs from this conversation "
                "are already known and the author explicitly asks to retry adoption, apply_story_proposals can report already_committed safely."
            ),
            args_model=ListProposalsArgs,
            category="story.proposals",
            access="read",
            handler=handlers['_list_pending_proposals'],
        ),
        ToolDefinition(
            name="apply_story_proposals",
            description=(
                "Apply exact pending or previously committed entity, material-profile, relationship, fact, or story-thread proposals created in this conversation. "
                "This tool is available only when the author's current message explicitly approves/adopts the proposals; "
                "that chat decision is the authorization, so do not ask for a second approval. It validates each proposal "
                "and records a Story Commit. For character, world, place, and other structured material profiles, "
                "apply the pending material proposal here after explicit approval. Never use it for drafts, outlines, "
                "blueprints, or directions. If an exact ID is already committed, it returns already_committed without writing again. "
                "Report the returned counts exactly; do not describe an already_committed item as newly written."
            ),
            args_model=ApplyStoryProposalsArgs,
            category="story.materials.apply",
            access="author_action",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers["_preview_apply_story_proposals"],
            handler=handlers["_apply_story_proposals"],
        ),
        ToolDefinition(
            name="reject_story_proposals",
            description=(
                "Reject exact pending story-material proposals visible in the current project's proposal list when the author's current request explicitly asks to reject or discard them. "
                "Read list_pending_proposals first and pass exact IDs. This only changes proposal status to rejected; it never writes canon or creates a Story Commit. "
                "If the author also asks for a replacement, stage it separately with stage_thread_change after rejection; do not invent an unrequested replacement."
            ),
            args_model=RejectStoryProposalsArgs,
            category="story.proposals",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers["_preview_reject_story_proposals"],
            handler=handlers["_reject_story_proposals"],
        ),
        ToolDefinition(
            name="list_story_card_sets",
            description="Legacy compatibility read for historical static card sets; not part of the Agent-first writing flow.",
            args_model=ListCardSetsArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=handlers['_list_story_card_sets'],
        ),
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
        ),
        ToolDefinition(
            name="list_story_narrative_runs",
            description="Read narrative director runs and their explicit job status.",
            args_model=ListNarrativeRunsArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_list_story_narrative_runs'],
        ),
        ToolDefinition(
            name="get_story_narrative_run",
            description="Read one narrative or setting run and its explicit durable job status.",
            args_model=NarrativeRunDetailArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_get_story_narrative_run'],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="list_story_setting_candidates",
            description="Read staged setting candidates without applying them to canon.",
            args_model=ListSettingCandidatesArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_list_story_setting_candidates'],
            max_result_chars=24_000,
        ),
        ToolDefinition(
            name="list_story_draft_candidates",
            description="Legacy compatibility read for historical draft candidates; the Agent-first flow writes chapters through write_chapter.",
            args_model=ListDraftCandidatesArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=handlers['_list_story_draft_candidates'],
        ),
        ToolDefinition(
            name="list_story_deliveries",
            description="Read previously created delivery artifacts without creating a new export.",
            args_model=ListDeliveriesArgs,
            category="story.narrative",
            access="read",
            handler=handlers['_list_story_deliveries'],
        ),
        ToolDefinition(
            name="get_story_delivery",
            description="Read one generated delivery artifact's manifest and preflight metadata without downloading it.",
            args_model=DeliveryDetailArgs,
            category="story.delivery",
            access="read",
            handler=handlers['_get_story_delivery'],
        ),
        ToolDefinition(
            name="preview_story_delivery",
            description="Run delivery preflight and return blocking issues, chapter order, and manifest without creating an artifact.",
            args_model=DeliveryPreviewArgs,
            category="story.delivery",
            access="read",
            handler=handlers['_preview_story_delivery'],
            max_result_chars=28_000,
        ),
    )
