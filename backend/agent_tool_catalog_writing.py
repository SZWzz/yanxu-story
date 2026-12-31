"""Chapter drafts, canon writes, staged changes and story workflows."""

from __future__ import annotations

from collections.abc import Mapping

from .agent_tool_contracts import ToolDefinition, ToolHandler
from .agent_tool_schemas import (
    AddStoryPositionPrecedenceArgs,
    CreateAuditArgs,
    CreateCardSetArgs,
    CreateDeliveryArgs,
    CreateNarrativeRunArgs,
    CreateSettingRunArgs,
    CreateStoryPositionArgs,
    DiscardCardSetArgs,
    FinalizeChapterDraftArgs,
    ReadChapterArgs,
    ReplaceStoryCardArgs,
    RunNarrativeArgs,
    SelectStoryCardArgs,
    StageChapterChangeArgs,
    StageChapterDraftSegmentArgs,
    StageDraftCandidateArgs,
    StageEntityChangeArgs,
    StageFactChangeArgs,
    StageMaterialChangeArgs,
    StageRelationshipChangeArgs,
    StageSemanticRefactorArgs,
    StageSettingCandidatesArgs,
    StageStoryChangeArgs,
    StageThreadChangeArgs,
    UpdateStoryCardArgs,
    WriteChapterArgs,
    WriteEntityChangeArgs,
    WriteFactChangeArgs,
    WriteMaterialChangeArgs,
    WriteRelationshipChangeArgs,
    WriteStoryTimeModelArgs,
    WriteThreadChangeArgs,
)


def writing_tools(handlers: Mapping[str, ToolHandler]) -> tuple[ToolDefinition, ...]:
    return (
        ToolDefinition(
            name="read_chapter",
            description="Read the current chapter document when the author asks about its prose.",
            args_model=ReadChapterArgs,
            category="story.read",
            access="read",
            handler=handlers['_read_chapter'],
        ),
        ToolDefinition(
            name="stage_chapter_draft_segment",
            description=(
                "Stage exactly one immutable, complete Markdown segment in a session-scoped chapter draft. "
                "Keep each segment at or below 5,000 characters (usually 3,500–5,000); reuse one draft_id, "
                "start segment_index at 1, and call this tool once per assistant response. This only stores a "
                "reviewable candidate and never changes chapter canon or creates a Story Commit."
            ),
            args_model=StageChapterDraftSegmentArgs,
            category="story.chapter.drafts",
            access="propose",
            side_effects=("candidate_write",),
            sequential=True,
            handler=handlers['_stage_chapter_draft_segment'],
            max_result_chars=3_000,
        ),
        ToolDefinition(
            name="finalize_chapter_draft",
            description=(
                "Assemble a long chapter from its staged segments only after every one-based index is present, "
                "contiguous, and hash-verified; freeze the aggregate as an immutable session draft. This does not "
                "write canon; the result includes length, hash, and a bounded beginning/end excerpt. Then call "
                "write_chapter with the same chapter_id and draft_id so its normal version-bound diff preview and "
                "explicit author approval remain required. Never concatenate partial provider tool arguments."
            ),
            args_model=FinalizeChapterDraftArgs,
            category="story.chapter.drafts",
            access="propose",
            side_effects=("candidate_write",),
            sequential=True,
            handler=handlers['_finalize_chapter_draft'],
            max_result_chars=3_000,
        ),
        ToolDefinition(
            name="write_chapter",
            description=(
                "Write a short complete Markdown body (up to 5,000 characters) or a finalized draft_id to a "
                "chapter's canonical document. For longer output, call stage_chapter_draft_segment once per response "
                "for each complete segment, then finalize_chapter_draft; pass the resulting draft_id here. This tool "
                "always shows a version-bound diff preview (large diffs may be shortened) and requires the author's explicit approval; "
                "non-archived chapters become completed and the write records a Story Commit."
            ),
            args_model=WriteChapterArgs,
            category="story.write",
            access="mutate",
            side_effects=("document_write", "canon_write"),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_write_chapter'],
            handler=handlers['_write_chapter'],
        ),
        ToolDefinition(
            name="manage_chapter",
            description=(
                "Create, update, or archive a chapter's metadata and optional Markdown through the author-approved "
                "chapter lifecycle path. The operation records a concrete before/after preview and one Story Commit; "
                "archiving is reversible and permanent deletion is intentionally unavailable to the Agent. Use it "
                "to create missing chapters before staging chapter blueprints."
            ),
            args_model=StageChapterChangeArgs,
            category="story.chapters",
            access="mutate",
            side_effects=("document_write", "canon_write"),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_chapter_change'],
            auto_commit_on_approval=True,
        ),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
            sequential=True,
            risk_level="low",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_material_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="stage_thread_change",
            description="Stage a validated story-thread candidate after author approval; canon remains unchanged until separate adoption.",
            args_model=StageThreadChangeArgs,
            category="story.propose",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_stage_thread_change'],
            auto_commit_on_approval=False,
        ),
        ToolDefinition(
            name="write_entity_change",
            description=(
                "Directly create or update one typed story entity after the author's current instruction asks for the change. "
                "Read the target first; for structured character, world, place, organization, faction, world-rule, object, "
                "or term profiles, read get_material_schema and provide builtin:<field> values in profile. This writes canon "
                "and records a Story Commit under the active authorization mode. It cannot delete; use stage_entity_change "
                "only when the author explicitly requests a proposal or deletion."
            ),
            args_model=WriteEntityChangeArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_direct_story_write'],
            handler=handlers['_stage_entity_change'],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="write_relationship_change",
            description=(
                "Directly create or update a validated story relationship when the author's current instruction asks for it. "
                "Read both entities and the relation-type catalog first. This writes canon and records a Story Commit under "
                "the active authorization mode. It cannot delete; use stage_relationship_change for an explicit proposal or deletion."
            ),
            args_model=WriteRelationshipChangeArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_direct_story_write'],
            handler=handlers['_stage_relationship_change'],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="write_fact_change",
            description=(
                "Directly create or update one validated story fact when the author's current instruction asks for it. "
                "Read the related entities and current facts first. This writes canon and records a Story Commit under "
                "the active authorization mode. It cannot delete; use stage_fact_change for an explicit proposal or deletion."
            ),
            args_model=WriteFactChangeArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_direct_story_write'],
            handler=handlers['_stage_fact_change'],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="write_material_change",
            description=(
                "Directly update an existing character, world, place, organization, world-rule, object, or term dossier "
                "when the author's current instruction asks for the change. Read get_material_schema and get_material_detail "
                "first; use get_material_extension_properties for custom fields. Provide built-in values under changes.profile "
                "and existing custom values under changes.extension_values keyed by field ID; null clears a value. This writes canon "
                "and records a Story Commit under the active authorization mode. Use stage_material_change only when the "
                "author explicitly requests a proposal, candidate, or reviewable draft. New custom field definitions use "
                "create_material_extension_field with separate high-risk approval. When a changed value takes effect at a "
                "known story point, pass effective_position_id from get_story_time_model; omit it when the point is unknown. "
                "Never infer the point from chapter numbering or calendar labels."
            ),
            args_model=WriteMaterialChangeArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_direct_story_write'],
            handler=handlers['_stage_material_change'],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="write_story_time_model",
            description=(
                "Update the current project's shared story-time convention (calendar, era, smallest unit, and "
                "free-form rules). Read get_story_time_model first and send its revision_id. This is a canonical "
                "project change: the exact proposal is shown for author approval and a Story Commit is recorded."
            ),
            args_model=WriteStoryTimeModelArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers["_preview_direct_story_write"],
            handler=handlers["_write_story_time_model"],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="create_story_position",
            description=(
                "Register one explicit story-time position, optionally linked to a chapter and calendar label. "
                "Do not invent ordinal order from chapter numbering. Read the time model first; this change "
                "requires author approval and records a Story Commit."
            ),
            args_model=CreateStoryPositionArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers["_preview_direct_story_write"],
            handler=handlers["_create_story_position"],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="add_story_position_precedence",
            description=(
                "Record an explicit 'before' relation between two registered story positions. This is an ordering "
                "constraint, not a causal claim; cycles are refused. The exact edge requires author approval and "
                "is saved in a Story Commit."
            ),
            args_model=AddStoryPositionPrecedenceArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers["_preview_direct_story_write"],
            handler=handlers["_add_story_position_precedence"],
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="write_thread_change",
            description=(
                "Directly create or update a story thread when the author's current instruction asks for it. Read the current "
                "thread and its referenced entities or chapters first. This writes canon and records a Story Commit under "
                "the active authorization mode. It cannot delete; use stage_thread_change for an explicit proposal or deletion."
            ),
            args_model=WriteThreadChangeArgs,
            category="story.materials.write",
            access="mutate",
            side_effects=("canon_write",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_direct_story_write'],
            handler=handlers['_stage_thread_change'],
            auto_commit_on_approval=True,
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
            side_effects=("candidate_write",),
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
            side_effects=("document_write", "canon_write"),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("workflow_run",),
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_narrative_run'],
        ),
        ToolDefinition(
            name="run_story_narrative",
            description=(
                "Execute one queued narrative run through the durable Yanxu worker after author approval. "
                "The worker records succeeded, failed, or unknown outcomes; this tool never writes chapter canon."
            ),
            args_model=RunNarrativeArgs,
            category="story.narrative",
            access="mutate",
            side_effects=("workflow_run", "candidate_write"),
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
            side_effects=("workflow_run",),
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
            side_effects=("candidate_write",),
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
            side_effects=("candidate_write",),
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
            side_effects=("audit_write",),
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
            side_effects=("delivery_write",),
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=handlers['_preview_reviewed_action'],
            handler=handlers['_create_story_delivery'],
        ),
        ToolDefinition(
            name="stage_story_change",
            description=(
                "Legacy compatibility adapter for the retired generic proposal path. It is not exposed to the "
                "Agent; use the typed authorized Yanxu tools instead."
            ),
            args_model=StageStoryChangeArgs,
            category="story.propose",
            access="propose",
            side_effects=("candidate_write",),
            requires_approval=True,
            model_visible=False,
            legacy=True,
            risk_level="medium",
            preview=handlers['_preview_stage_story_change'],
            handler=handlers['_stage_story_change'],
        ),
    )
