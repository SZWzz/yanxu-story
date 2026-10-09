"""Pydantic input schemas for the server-owned Agent tool catalog."""

from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictToolArgs(BaseModel):
    """All model-visible tool arguments reject authority/typo fields."""

    model_config = ConfigDict(extra="forbid")


def _validate_nested_payload(value: Any, *, depth: int = 0) -> None:
    if depth > 8:
        raise ValueError("payload depth exceeds the tool argument limit")
    if isinstance(value, Mapping):
        if len(value) > 256:
            raise ValueError("payload item count exceeds the tool argument limit")
        for key, item in value.items():
            if len(str(key)) > 200:
                raise ValueError("payload key length exceeds the tool argument limit")
            _validate_nested_payload(item, depth=depth + 1)
    elif isinstance(value, (list, tuple)):
        if len(value) > 256:
            raise ValueError("payload item count exceeds the tool argument limit")
        for item in value:
            _validate_nested_payload(item, depth=depth + 1)


class _NoArgs(StrictToolArgs):
    """Schema for tools that need no arguments."""


class ListDirectoryArgs(StrictToolArgs):
    path: str = Field(default=".", max_length=400, description="Directory inside the project workspace")
    recursive: bool = Field(default=False, description="Whether to include nested entries")
    max_entries: int = Field(default=100, ge=1, le=500, description="Maximum entries to return")


class ReadFileArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="File path inside the project workspace")
    max_chars: int = Field(default=40_000, ge=100, le=100_000, description="Maximum characters to return")
    start_line: int | None = Field(default=None, ge=1, description="Optional one-based first line")
    end_line: int | None = Field(default=None, ge=1, description="Optional one-based last line")


class SearchFilesArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Text to find in workspace files")
    path: str = Field(default=".", max_length=400, description="Directory or file subtree to search")
    pattern: str = Field(default="*.md", max_length=120, description="Filename glob, for example *.md")
    max_results: int = Field(default=50, ge=1, le=200, description="Maximum matching lines")
    case_sensitive: bool = Field(default=False, description="Whether matching is case-sensitive")


class WriteFileArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="File path inside the project workspace")
    content: str = Field(max_length=200_000, description="UTF-8 text to write")
    mode: Literal["replace", "append"] = Field(default="replace", description="Write mode")
    expected_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional SHA-256 of the file content previously read by the Agent",
    )


class ApplyPatchArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="File path inside the project workspace")
    find: str = Field(min_length=1, max_length=100_000, description="Exact text to replace")
    replace: str = Field(max_length=100_000, description="Replacement text")
    expected_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional SHA-256 of the file content previously read by the Agent",
    )
    replace_all: bool = Field(default=False, description="Replace every exact occurrence instead of one occurrence")


class RunBashArgs(StrictToolArgs):
    command: str = Field(min_length=1, max_length=4_000, description="Bash command to run")
    cwd: str = Field(default=".", max_length=400, description="Working directory inside the project workspace")
    timeout_seconds: int = Field(default=15, ge=1, le=30, description="Execution timeout")
    max_output_chars: int = Field(default=20_000, ge=100, le=50_000, description="Output limit")


class ListSkillsArgs(StrictToolArgs):
    query: str = Field(default="", max_length=200, description="Optional name or description filter")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum skills to return")


class ViewSkillArgs(StrictToolArgs):
    name: str = Field(min_length=1, max_length=64, description="Agent Skill name")
    path: str = Field(default="SKILL.md", max_length=400, description="Optional relative file inside the Skill")
    max_chars: int = Field(default=40_000, ge=100, le=100_000, description="Maximum content characters")


class ManageSkillArgs(StrictToolArgs):
    action: Literal["create", "update", "edit", "delete", "write_file", "remove_file"]
    name: str = Field(min_length=1, max_length=64, description="Lowercase kebab-case Agent Skill name")
    content: str = Field(default="", max_length=200_000, description="Complete SKILL.md for create/update/edit")
    path: str = Field(default="", max_length=400, description="Relative supporting file path")
    file_content: str = Field(default="", max_length=100_000, description="Supporting text file content")
    expected_hash: str | None = Field(default=None, min_length=64, max_length=64, description="Expected hash from the approval preview")


class GitStatusArgs(StrictToolArgs):
    path: str = Field(default=".", max_length=400, description="Workspace path to inspect")
    max_output_chars: int = Field(default=20_000, ge=100, le=50_000, description="Output limit")


class GitDiffArgs(StrictToolArgs):
    path: str = Field(default=".", max_length=400, description="Workspace path to diff")
    cached: bool = Field(default=False, description="Read the staged diff instead of the working diff")
    max_output_chars: int = Field(default=30_000, ge=100, le=50_000, description="Output limit")


class SearchStoryArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Text to find in the current story project")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of matches")


class ListChaptersArgs(StrictToolArgs):
    status: str | None = Field(default=None, max_length=80, description="Optional chapter status filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of chapters")


class ListEntitiesArgs(StrictToolArgs):
    kind: str | None = Field(default=None, max_length=80, description="Optional entity kind filter")
    query: str = Field(default="", max_length=500, description="Optional name, alias, or summary search")
    status: str | None = Field(default=None, max_length=80, description="Optional entity status filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of entities")


class ListRelationshipsArgs(StrictToolArgs):
    entity_id: str | None = Field(default=None, max_length=200, description="Match either endpoint entity")
    source_entity_id: str | None = Field(default=None, max_length=200, description="Optional source entity")
    target_entity_id: str | None = Field(default=None, max_length=200, description="Optional target entity")
    relation_type: str | None = Field(default=None, max_length=120, description="Optional relation type")
    status: str | None = Field(default=None, max_length=80, description="Optional relationship status")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum number of relationships")


class ListFactsArgs(StrictToolArgs):
    entity_id: str | None = Field(default=None, max_length=200, description="Match either fact endpoint entity")
    predicate: str | None = Field(default=None, max_length=200, description="Optional fact predicate")
    status: str | None = Field(default=None, max_length=80, description="Optional fact status")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum number of facts")


class ListThreadsArgs(StrictToolArgs):
    status: str | None = Field(default=None, max_length=80, description="Optional story-line status")
    query: str = Field(default="", max_length=500, description="Optional title or summary search")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of story lines")


class ListProposalsArgs(StrictToolArgs):
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of proposals")


class ApplyStoryProposalsArgs(StrictToolArgs):
    proposal_ids: list[str] = Field(
        min_length=1,
        max_length=12,
        description="Exact pending story-material proposal IDs explicitly approved by the author in this conversation",
    )

    @field_validator("proposal_ids")
    @classmethod
    def validate_proposal_ids(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item or len(item) > 200 for item in normalized):
            raise ValueError("proposal IDs must be non-empty and at most 200 characters")
        if len(set(normalized)) != len(normalized):
            raise ValueError("proposal IDs must not contain duplicates")
        return normalized


class ListCardSetsArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Optional chapter filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of card sets")


class ListNarrativeRunsArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Optional chapter filter")
    kind: str | None = Field(default=None, max_length=120, description="Optional run kind filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of narrative runs")


class ListDraftCandidatesArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Optional chapter filter")
    status: str | None = Field(default=None, max_length=80, description="Optional candidate status")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of candidates")


class ListDeliveriesArgs(StrictToolArgs):
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of delivery artifacts")


class ReadChapterArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Chapter id; defaults to the current chapter")


class WriteChapterArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200, description="Chapter id to update")
    content: str = Field(min_length=1, max_length=200_000, description="Complete Markdown content for the chapter")
    expected_revision_id: str | None = Field(default=None, max_length=200, description="Optional chapter revision observed by the Agent; the server binds the approved preview revision")
    author_message: str = Field(default="", max_length=240, description="Optional Story Commit message")


class StageStoryChangeArgs(StrictToolArgs):
    kind: str = Field(min_length=1, max_length=80, description="Proposal kind")
    payload: dict[str, Any] = Field(description="Reviewable change payload")
    commit_message: str = Field(default="", max_length=240, description="Optional author-facing summary")

    @field_validator("payload")
    @classmethod
    def validate_payload_budget(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_nested_payload(value)
        if serialized_size(value) > 40_000:
            raise ValueError("payload exceeds the aggregate tool argument limit")
        return value


class AskUserQuestionArgs(StrictToolArgs):
    question: str = Field(min_length=1, max_length=500, description="The question to show the author")
    options: list[str] = Field(default_factory=list, max_length=8, description="Optional answer options")

    @field_validator("options")
    @classmethod
    def validate_options(cls, value: list[str]) -> list[str]:
        if any(len(item) > 500 for item in value):
            raise ValueError("question option exceeds the tool argument limit")
        return value


ToolCapabilityId = Literal[
    "story.context",
    "story.context.preview",
    "chapter.read",
    "chapter.edit",
    "story.direction",
    "materials.read",
    "materials.propose",
    "materials.apply",
    "story.semantics",
    "story.semantics.apply",
    "story.review",
    "story.history",
    "story.diagnostics",
    "narrative.catalog",
    "narrative.run",
    "setting.catalog",
    "setting.run",
    "story.delivery",
    "story.blueprint",
    "story.blueprint.propose",
    "workspace.read",
    "workspace.write",
    "workspace.git",
    "workspace.runtime",
    "workspace.command",
    "memory.read",
    "memory.write",
    "memory.forget",
    "skills.read",
    "skills.write",
    "conversation",
    "routing.discovery",
]


class RequestToolCapabilitiesArgs(StrictToolArgs):
    groups: list[ToolCapabilityId] = Field(
        min_length=1,
        max_length=3,
        description="One to three capability group IDs from the StoryIDE tool directory",
    )

    @field_validator("groups")
    @classmethod
    def validate_groups(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("capability groups must be distinct")
        return value


class AskStoryDirectionArgs(StrictToolArgs):
    """An Agent-generated story-direction question shown as a card-like pause."""

    chapter_id: str | None = Field(default=None, max_length=200)
    question: str = Field(min_length=8, max_length=500, description="The chapter-specific direction question to show the author")
    options: list[str] = Field(min_length=2, max_length=4, description="Two to four concrete story directions")

    @field_validator("options")
    @classmethod
    def validate_direction_options(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            option = str(item or "").strip()
            if not option:
                raise ValueError("story direction option cannot be empty")
            if len(option) > 500:
                raise ValueError("story direction option exceeds the tool argument limit")
            folded = option.casefold()
            if folded in seen:
                raise ValueError("story direction options must be distinct")
            seen.add(folded)
            normalized.append(option)
        return normalized


# Compatibility name for callers that still construct the pre-Agent-first
# schema directly. The model-visible tool is intentionally named
# ``ask_story_direction`` below; ``draw_cards`` is a hidden legacy alias.
DrawCardsArgs = AskStoryDirectionArgs


class SearchStoryContextArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Project text or concept to retrieve")
    limit: int = Field(default=20, ge=1, le=20, description="Maximum retrieval results")
    include_story_data: bool = Field(default=True, description="Include structured story-state matches")


class OpenStoryKnowledgeArgs(StrictToolArgs):
    source_id: str = Field(min_length=6, max_length=500, description="Mounted note source id returned by search_story_context")
    expected_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", description="SHA-256 fingerprint returned by search_story_context")
    expected_generation: str | None = Field(default=None, max_length=200, description="Knowledge generation returned by search_story_context")
    max_bytes: int = Field(default=4_000, ge=1, le=8_192, description="Maximum UTF-8 excerpt bytes")


class SearchAgentMemoryArgs(StrictToolArgs):
    query: str = Field(default="", max_length=500, description="Agent memory concept to retrieve")
    limit: int = Field(default=8, ge=1, le=20, description="Maximum active memories to return")


class SearchAgentHistoryArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Text to find in prior user and assistant messages")
    session_id: str | None = Field(default=None, max_length=200, description="Optional project-local session filter")
    limit: int = Field(default=10, ge=1, le=20, description="Maximum matching messages to return")


class OpenAgentHistoryArgs(StrictToolArgs):
    session_id: str = Field(min_length=1, max_length=200)
    turn_id: str = Field(min_length=1, max_length=200)
    speaker: Literal["user", "assistant"] | None = None
    max_chars: int = Field(default=4_000, ge=1, le=8_000)


class GetAgentMemoryArgs(StrictToolArgs):
    memory_id: str = Field(min_length=1, max_length=200, description="Agent memory identifier")


class ProposeAgentMemoryArgs(StrictToolArgs):
    kind: Literal["preference", "workflow", "lesson", "episode", "constraint", "summary"]
    content: str = Field(min_length=1, max_length=20_000, description="Memory content without secrets or hidden reasoning")
    title: str = Field(default="", max_length=240, description="Short memory title")
    summary: str = Field(default="", max_length=2_000, description="Optional bounded memory summary")
    confidence: float = Field(default=0.5, ge=0, le=1, description="Confidence in the proposed memory")


class ForgetAgentMemoryArgs(StrictToolArgs):
    memory_id: str = Field(min_length=1, max_length=200, description="Agent memory identifier")
    expected_revision: int = Field(ge=1, le=1_000_000, description="Memory revision previously read by the Agent")


class PreviewStoryContextArgs(StrictToolArgs):
    scene: str = Field(default="chapter_generation", max_length=80)
    chapter_id: str | None = Field(default=None, max_length=200)
    query: str = Field(default="", max_length=500)
    scope: Literal["pov", "author", "project"] = "pov"
    max_chars: int = Field(default=12_000, ge=128, le=32_000)
    tag_filters: list[str] = Field(default_factory=list, max_length=20)
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    excluded_source_ids: list[str] = Field(default_factory=list, max_length=100)
    # 没绑本章的 preview 也要能按某个视角读：这时候视角人物只能由调用方给。
    # 故事时点同理 —— 历史阶段过滤（K04 那条轴）没有它就只能报"无从判"。
    viewer_entity_id: str | None = Field(default=None, max_length=200)
    story_position_id: str | None = Field(default=None, max_length=200)
    reader_position_id: str | None = Field(default=None, max_length=200)

    @field_validator("tag_filters", "source_ids", "excluded_source_ids")
    @classmethod
    def validate_context_ids(cls, value: list[str]) -> list[str]:
        if any(len(item) > 200 for item in value):
            raise ValueError("context source identifier exceeds the tool argument limit")
        return value


class StoryIdArgs(StrictToolArgs):
    id: str = Field(min_length=1, max_length=200)


class MaterialEntityArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200, description="Existing material entity stable ID")


class MaterialSchemaArgs(StrictToolArgs):
    entity_id: str | None = Field(default=None, min_length=1, max_length=200)
    kind: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_target(self) -> "MaterialSchemaArgs":
        if (self.entity_id is None) == (self.kind is None):
            raise ValueError("provide exactly one of entity_id or kind")
        return self


class ChapterSemanticArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200)


class StoryReferenceArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=100, ge=1, le=300)


class ListAuditsArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=20, ge=1, le=100)


class ListFindingsArgs(StrictToolArgs):
    audit_id: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=50, ge=1, le=200)


class CommitListArgs(StrictToolArgs):
    limit: int = Field(default=20, ge=1, le=100)


class CommitDiffArgs(StrictToolArgs):
    commit_id: str = Field(min_length=1, max_length=200)
    target_commit_id: str | None = Field(default=None, max_length=200)


class DeliveryPreviewArgs(StrictToolArgs):
    format: Literal["markdown", "html"] = "markdown"


class DeliveryDetailArgs(StrictToolArgs):
    artifact_id: str = Field(min_length=1, max_length=200)


class CardSetDetailArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)


class NarrativeRunDetailArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


class ListSettingCandidatesArgs(StrictToolArgs):
    run_id: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=20, ge=1, le=100)


class StageEntityChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    entity_id: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(
        default=None,
        max_length=12_000,
        description="Short overview only. For a new entity use profile for structured archive fields; for an existing entity use stage_material_change.",
    )
    aliases: list[str] | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, max_length=40)
    metadata: dict[str, Any] | None = None
    profile: dict[str, Any] | None = Field(
        default=None,
        description="For create only: structured profile values keyed by builtin:<field> IDs from get_material_schema(kind).",
    )
    expected_revision_id: str | None = Field(default=None, max_length=200)
    expected_updated_at: str | None = Field(default=None, max_length=80)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("metadata")
    @classmethod
    def validate_metadata(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("entity metadata exceeds the aggregate tool argument limit")
        return value

    @field_validator("profile")
    @classmethod
    def validate_profile(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("entity profile exceeds the aggregate tool argument limit")
        return value


class StageRelationshipChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    relationship_id: str | None = Field(default=None, max_length=200)
    source_entity_id: str | None = Field(default=None, max_length=200)
    target_entity_id: str | None = Field(default=None, max_length=200)
    relation_type: str | None = Field(default=None, max_length=120)
    direction: Literal["directed", "symmetric"] | None = None
    status: str | None = Field(default=None, max_length=40)
    valid_from: str | None = Field(default=None, max_length=80)
    valid_to: str | None = Field(default=None, max_length=80)
    visibility: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=40)
    confidence: str | None = Field(default=None, max_length=40)
    source_stamp: str | None = Field(default=None, max_length=500)
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=12_000)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("evidence", "metadata")
    @classmethod
    def validate_relationship_payload(cls, value: Any) -> Any:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("relationship payload exceeds the aggregate tool argument limit")
        return value


class StageFactChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    fact_id: str | None = Field(default=None, max_length=200)
    subject_entity_id: str | None = Field(default=None, max_length=200)
    predicate: str | None = Field(default=None, max_length=200)
    object_entity_id: str | None = Field(default=None, max_length=200)
    object_value: str | None = Field(default=None, max_length=12_000)
    status: str | None = Field(default=None, max_length=40)
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    valid_from: str | None = Field(default=None, max_length=80)
    valid_to: str | None = Field(default=None, max_length=80)
    source: str | None = Field(default=None, max_length=40)
    confidence: str | None = Field(default=None, max_length=40)
    source_stamp: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=12_000)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("evidence", "metadata")
    @classmethod
    def validate_fact_payload(cls, value: Any) -> Any:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("fact payload exceeds the aggregate tool argument limit")
        return value


class StageThreadChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    thread_id: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=12_000)
    status: str | None = Field(default=None, max_length=40)
    entity_ids: list[str] | None = Field(default=None, max_length=50)
    chapter_ids: list[str] | None = Field(default=None, max_length=50)
    source_stamp: str | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("metadata")
    @classmethod
    def validate_thread_metadata(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("thread metadata exceeds the aggregate tool argument limit")
        return value


class StageChapterChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "archive"]
    chapter_id: str | None = Field(default=None, max_length=200)
    note_path: str | None = Field(default=None, max_length=400)
    title: str | None = Field(default=None, max_length=300)
    status: str | None = Field(default=None, max_length=40)
    pov_entity_id: str | None = Field(default=None, max_length=200)
    participant_entity_ids: list[str] | None = Field(default=None, max_length=50)
    contract: dict[str, Any] | None = None
    content: str | None = Field(default=None, max_length=100_000)
    expected_revision_id: str | None = Field(default=None, max_length=200)
    expected_updated_at: str | None = Field(default=None, max_length=80)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("contract")
    @classmethod
    def validate_contract(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 30_000:
                raise ValueError("chapter contract exceeds the aggregate tool argument limit")
        return value


class StageSemanticRefactorArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    entity_id: str = Field(min_length=1, max_length=200)
    replacement: str = Field(min_length=1, max_length=300)
    expected_revision_id: str | None = Field(default=None, max_length=200)
    expected_input_fingerprint: str | None = Field(default=None, min_length=64, max_length=64)
    commit_message: str = Field(default="", max_length=240)


class CreateCardSetArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    expected_revision_id: str | None = Field(default=None, max_length=200)
    count: int = Field(default=3, ge=1, le=5)
    seed: int | None = None
    query: str = Field(default="", max_length=500)
    max_chars: int = Field(default=12_000, ge=128, le=32_000)


class UpdateStoryCardArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)
    card_id: str = Field(min_length=1, max_length=200)
    locked: bool | None = None
    author_notes: str | None = Field(default=None, max_length=4_000)


class ReplaceStoryCardArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)
    card_id: str = Field(min_length=1, max_length=200)
    seed: int | None = None


class SelectStoryCardArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)
    card_id: str = Field(min_length=1, max_length=200)


class DiscardCardSetArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)


class CreateNarrativeRunArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    kind: Literal["direction", "outline", "draft", "review"]
    card_set_id: str | None = Field(default=None, max_length=200)
    selected_card_id: str | None = Field(default=None, max_length=200)
    author_instruction: str = Field(default="", max_length=8_000)
    query: str = Field(default="", max_length=500)
    max_chars: int = Field(default=12_000, ge=128, le=32_000)
    max_tokens: int | None = Field(default=None, ge=256, le=16_000)


class RunNarrativeArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200, description="Queued narrative run id")


class CreateSettingRunArgs(StrictToolArgs):
    scene: str = Field(default="relationship_analysis", max_length=80)
    scope: Literal["project", "author"] = "project"
    author_instruction: str = Field(default="", max_length=8_000)
    query: str = Field(default="", max_length=500)
    max_chars: int = Field(default=12_000, ge=128, le=32_000)
    max_tokens: int | None = Field(default=None, ge=256, le=16_000)


class StageDraftCandidateArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200)
    title: str = Field(default="", max_length=300)
    content: str | None = Field(default=None, max_length=100_000)
    risks: list[dict[str, Any]] = Field(default_factory=list, max_length=20)

    @field_validator("risks")
    @classmethod
    def validate_risks(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _validate_nested_payload(value)
        if serialized_size(value) > 20_000:
            raise ValueError("draft risks exceed the aggregate tool argument limit")
        return value


class StageSettingCandidatesArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


class CreateAuditArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    chapter_revision_id: str | None = Field(default=None, max_length=200)
    run_rules: bool = True


class CreateDeliveryArgs(StrictToolArgs):
    format: Literal["markdown", "html"] = "markdown"
    title: str | None = Field(default=None, max_length=300)
    source_story_commit_id: str | None = Field(default=None, max_length=200)


# --- 蓝图（B09）------------------------------------------------------------------
#
# 只有两个动作：读当前规划、暂存一份提案。**没有**采用参数，也没有 source/operation 字段：
# 来源与操作号由服务端工具上下文产生，模型无法自带（StrictToolArgs 的 extra='forbid'
# 会让这类多余字段直接变成 args_invalid）。


class ReadBlueprintArgs(StrictToolArgs):
    scope_key: str | None = Field(
        default=None,
        max_length=220,
        description="'book' 或 'chapter:<id>'；省略时用本任务绑定的作用域（未绑定章节则为全书）",
    )


class StageBlueprintProposalArgs(StrictToolArgs):
    scope_key: str | None = Field(
        default=None,
        max_length=220,
        description="'book' 或 'chapter:<id>'；省略时用本任务绑定的作用域",
    )
    content: dict[str, Any] = Field(
        description="完整蓝图内容（book 或 chapter 形状）；字段与预算由服务端校验，超限整份拒绝",
    )
    expected_current_hash: str = Field(
        min_length=1,
        max_length=64,
        description="read_blueprint 返回的 content_hash，原样回传",
    )
    expected_adopted_revision_id: str | None = Field(default=None, max_length=200)
    expected_book_revision_id: str | None = Field(default=None, max_length=200)


class StageMaterialChangeArgs(StrictToolArgs):
    """资料候选的模型侧输入：只有目标、来源版本、候选内容与理由。

    项目、Provider、模型由服务端决定；通用档案字段用稳定 builtin:<field> 身份，新增扩展属性必须走候选。
    候选只暂存，名称/简介/预设档案和新属性（字段定义及初始值）最终都由作者选择是否采用。
    """

    entity_id: str = Field(max_length=200, description="Target material entity id")
    source_revision: str | None = Field(
        default=None,
        max_length=200,
        description="Revision the model saw; the server binds the stored revision and refuses a stale one",
    )
    changes: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Bounded change: name, summary, profile keyed by builtin:<field> IDs returned by get_material_schema, "
            "or new_attribute_suggestions. Use profile for structured character, world, place, and other dossier fields; "
            "summary is only the short overview. If a needed fact is not one of those built-in profile fields, "
            "propose a custom field as {name, kind, value, note}; kind is text, long_text, or number, and value is "
            "the proposed initial value (for example, {name: '修为', kind: 'text', value: '筑基期'}). The field "
            "definition and value remain staged until the author adopts them."
        ),
    )
    reason: str = Field(default="", max_length=500, description="Why the candidate is proposed")
