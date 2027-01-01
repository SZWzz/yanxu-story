"""Pydantic input schemas for the server-owned Agent tool catalog."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .agent_limits import serialized_size
from .agent_plot_schema import SCENES_SCHEMA, SNAPSHOT_SCHEMA
from .story_state_base import THREAD_STATUSES
from .agent_skill_routing import (
    MAX_SKILL_CATEGORY_CHARS,
    MAX_SKILL_ROUTING_CUES,
    MAX_SKILL_ROUTING_CUE_CHARS,
    normalize_category_id,
)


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


class PlotGraphArgs(StrictToolArgs):
    graph_id: str = Field(min_length=1, max_length=160)


class ReadPlotGraphArgs(PlotGraphArgs):
    offset: int = Field(default=0, strict=True, ge=0, le=160)
    limit: int = Field(default=16, strict=True, ge=1, le=64)


class ReadPlotNodeArgs(PlotGraphArgs):
    node_id: str = Field(min_length=1, max_length=128)


class GetPlotChangesArgs(PlotGraphArgs):
    since: int = Field(strict=True, ge=0)


class _VersionedPlot(PlotGraphArgs):
    expected_revision: int = Field(strict=True, ge=0)


class RequestPlotConfirmationArgs(_VersionedPlot):
    review_requested: bool = Field(default=False, strict=True, description="Request a read-only second opinion in auto mode.")


_PlotContent = Annotated[
    dict[str, Any],
    Field(
        description="Complete snapshot: nodes, edges, routes, selected_route_id. See story-plot for the format.",
        json_schema_extra=SNAPSHOT_SCHEMA,
    ),
]
_PLOT_REFERENCE = "参见 story-plot 的 references/plot-graph-schema.md。"


def _plot_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("content 的 JSON 对象含重复字段。")
    return obj


def _check_plot_budget(name: str, value: Any) -> None:
    from .story_canonical import canonical_size
    from .story_plot_rules import MAX_BYTES

    _validate_nested_payload(value)
    try:
        size = canonical_size(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} 只支持有效的 JSON 值。") from exc
    if size > MAX_BYTES:
        raise ValueError(f"{name} 为 {size} 字节，超过 {MAX_BYTES // 1024} KiB，请缩减剧情内容。")


def _plot_fields(path: str, item: Any, required: set[str], allowed: set[str]) -> None:
    if not isinstance(item, dict):
        raise ValueError(f"{path} 必须是对象。{_PLOT_REFERENCE}")
    errors = []
    if missing := required - item.keys():
        errors.append("缺少 " + "、".join(sorted(missing)))
    if extra := item.keys() - allowed:
        errors.append("多余 " + "、".join(sorted(map(str, extra))[:8])[:160])
    if errors:
        raise ValueError(f"{path} {'，'.join(errors)}。{_PLOT_REFERENCE}")


class _PlotSnapshot(StrictToolArgs):
    model_config = ConfigDict(hide_input_in_errors=True)
    content: _PlotContent

    @field_validator("content", mode="before")
    @classmethod
    def decode_plot_snapshot(cls, value: Any) -> dict[str, Any]:
        """Read one legacy JSON layer without changing the raw call used for approval."""
        from .story_plot_rules import MAX_BYTES

        if isinstance(value, str):
            if len(value) > MAX_BYTES or len(value.encode("utf-8")) > MAX_BYTES:
                raise ValueError(f"content 超过 {MAX_BYTES // 1024} KiB，请缩减剧情图。")
            try:
                value = json.loads(value, object_pairs_hook=_plot_json_object)
            except (json.JSONDecodeError, RecursionError) as exc:
                raise ValueError(f"content 必须是完整的 JSON 对象。{_PLOT_REFERENCE}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"content 必须是对象，勿重复序列化。{_PLOT_REFERENCE}")
        if "schema_version" in value:
            version = value["schema_version"]
            if type(version) is not int or version != 1:
                raise ValueError("content 只兼容整数 schema_version=1。请直接提交四项剧情图字段。")
            value = {key: item for key, item in value.items() if key != "schema_version"}
        return value

    @field_validator("content")
    @classmethod
    def check_plot_shape(cls, value: dict[str, Any]) -> dict[str, Any]:
        from .story_plot_rules import CONTENT_KEYS, EDGE_KEYS, NODE_KEYS, ROUTE_KEYS

        _check_plot_budget("content", value)
        keys = set(CONTENT_KEYS)
        _plot_fields("content", value, keys, keys)
        for name, required, allowed in (
            ("nodes", {"id", "title"}, NODE_KEYS),
            ("edges", EDGE_KEYS, EDGE_KEYS),
            ("routes", ROUTE_KEYS, ROUTE_KEYS),
        ):
            if not isinstance(value[name], list):
                raise ValueError(f"content.{name} 必须是数组。{_PLOT_REFERENCE}")
            for i, item in enumerate(value[name]):
                _plot_fields(f"content.{name}[{i}]", item, required, allowed)
        return value


class StagePlotGraphArgs(_PlotSnapshot):
    model_config = ConfigDict(json_schema_extra={"oneOf": [{"required": ["scenes"]}, {"required": ["content"]}]})
    content: _PlotContent = Field(default_factory=dict)
    scenes: list[dict[str, Any]] = Field(
        default_factory=list,
        min_length=1,
        max_length=4,
        strict=True,
        description=(
            "Append 1-4 new scenes in order. Each: title, optional action, outcome, actors (names), "
            "thread (title), reason, link, from_scene. No IDs."
        ),
        json_schema_extra=SCENES_SCHEMA,
    )
    chapter_id: str = Field(default="", max_length=160)
    blueprint_draft_id: str = Field(default="", max_length=160)
    graph_id: str = Field(default="", max_length=160)
    expected_revision: int | None = Field(default=None, strict=True, ge=0)

    @model_validator(mode="after")
    def require_batch_identity(self):
        if ("content" in self.model_fields_set) == ("scenes" in self.model_fields_set):
            raise ValueError(f"scenes 与 content 必须二选一。建议用 scenes 追加 1–4 个场景。{_PLOT_REFERENCE}")
        if bool(self.graph_id) != (self.expected_revision is not None):
            raise ValueError("Repeat batches require both graph_id and expected_revision")
        if self.graph_id and (self.blueprint_draft_id or self.chapter_id):
            raise ValueError("A batch cannot change its chapter or blueprint")
        if self.scenes:
            from .agent_plot_scenes import validate_scenes

            _check_plot_budget("scenes", self.scenes)
            validate_scenes(self.scenes)
        return self


class ProposePlotPatchArgs(_PlotSnapshot, _VersionedPlot):
    reason: str = Field(min_length=1, max_length=2000)


class _NoArgs(StrictToolArgs):
    """Schema for tools that need no arguments."""


class OpeningWorkflowArgs(StrictToolArgs):
    # Replay the P8–P10 declaration verbatim for an already admitted turn.
    model_config = ConfigDict(title="CreativeWorkflowArgs")
    action: Literal["inspect", "prepare", "propose"]
    workflow: Literal["book_creation", "book_blueprint", "material_building"] = "book_creation"


class CreativeWorkflowArgs(StrictToolArgs):
    action: Literal["inspect", "prepare", "propose"]
    workflow: Literal["book_creation", "book_blueprint", "material_building", "chapter_planning",
                      "plot_orchestration", "chapter_drafting", "consistency_review"] = "book_creation"


class PreparePlotArgs(StrictToolArgs):
    action: Literal["prepare"]
    workflow: Literal["plot_orchestration"]


class PrepareDraftArgs(StrictToolArgs):
    action: Literal["prepare"]
    workflow: Literal["chapter_drafting"]


class PrepareReportArgs(StrictToolArgs):
    action: Literal["prepare"]
    workflow: Literal["consistency_review"]


class SuggestCreationStepArgs(StrictToolArgs):
    step: Literal["discuss_book", "review_book", "discuss_materials", "plan_chapter", "review_plot",
                  "trial_excerpt", "choose_chapter", "choose_range", "choose_plot"]
    reason: str = Field(default="", max_length=120, pattern=r"^[^\x00-\x1f]*$")


class GetStoryRulesArgs(StrictToolArgs):
    modules: list[str] | None = Field(
        default=None,
        description="Optional module filter, e.g. ['world'], ['entities']; omit for all.",
    )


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


class WebSearchArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Public web search query")
    max_results: int = Field(default=5, ge=1, le=6, description="Maximum search results")

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("search query cannot be empty")
        return normalized


class WebFetchArgs(StrictToolArgs):
    url: str = Field(
        min_length=1,
        max_length=2_048,
        description="Public HTTPS webpage URL from search results or the author's message",
    )
    max_chars: int = Field(default=8_000, ge=500, le=12_000, description="Maximum extracted text characters")


class CalculateArgs(StrictToolArgs):
    expression: str = Field(min_length=1, max_length=512, description="Arithmetic expression using numbers, parentheses, +, -, *, /, and integer powers")


class ReadDocumentArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="Relative supported document path inside the current project workspace")
    max_chars: int = Field(default=10_000, ge=500, le=20_000, description="Maximum extracted document characters")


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
    category: str | None = Field(default=None, max_length=48, description="Optional Skill routing category filter")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum skills to return")

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str | None) -> str | None:
        return normalize_category_id(value, allow_unclassified=True) if value is not None else None


class SkillStoreSearchArgs(StrictToolArgs):
    keyword: str = Field(min_length=1, max_length=80, description="Search keyword, author's language.")
    limit: int = Field(default=10, ge=1, le=20, description="Max results 1–20.")
    page: int = Field(default=1, ge=1, le=50, description="Page number.")


class SkillStoreInspectArgs(StrictToolArgs):
    namespace: str = Field(min_length=1, max_length=64, description="Publisher handle from search.")
    slug: str = Field(min_length=1, max_length=64, description="Package slug.")
    version: str | None = Field(default=None, max_length=64, description="Optional version; latest if omitted.")


class InstallAttachedSkillArchiveArgs(StrictToolArgs):
    category: str = Field(
        min_length=1,
        max_length=48,
        description="先看附件 SKILL.md 并 list_skills 复用分类；新建自定义分类需写清 category_description。小写 kebab-case。",
    )
    category_description: str | None = Field(
        default=None,
        max_length=240,
        description="仅新建自定义分类时必填；已有分类省略或逐字复用定义，不可冲突。",
    )
    when_to_use: list[str] = Field(
        min_length=1,
        max_length=6,
        description="1–6 条具体触发条件，不要重复分类定义。",
    )
    avoid_when: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="最多 6 条不应加载此 Skill 的相邻任务。",
    )
    allowed_tools: list[str] | None = Field(
        default=None,
        max_length=64,
        description="可选适配：该 Skill 声明会使用的宿主工具名（须真实存在于宿主工具目录；只是声明，不授予权限）。",
    )
    requires_tools: list[str] | None = Field(
        default=None,
        max_length=64,
        description="可选适配：硬依赖的宿主工具名；必须是 allowed_tools 的子集，省略表示没有硬依赖。",
    )
    archive_id: str | None = Field(
        default=None,
        max_length=32,
        description="可选：skill_store_inspect 返回的私有暂存 archive_id；省略时使用当前消息附带的 Skill ZIP。",
    )
    sha256: str | None = Field(
        default=None,
        max_length=64,
        description="可选：与 archive_id 配套的 SHA-256，批准阶段按它校验暂存包未被调换。",
    )

    @field_validator("when_to_use", "avoid_when")
    @classmethod
    def validate_skill_routing_cues(cls, value: list[str]) -> list[str]:
        normalized = [" ".join(item.split()) for item in value]
        if any(not item or len(item) > 240 for item in normalized):
            raise ValueError("Skill routing cues must be 1 to 240 characters")
        return list(dict.fromkeys(normalized))

    @field_validator("allowed_tools", "requires_tools")
    @classmethod
    def validate_skill_tool_decls(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized = [" ".join(item.split()) for item in value]
        if any(not item or len(item) > 128 for item in normalized):
            raise ValueError("Skill tool declarations must be non-empty names of at most 128 characters")
        return list(dict.fromkeys(normalized))

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        return normalize_category_id(value)

    @field_validator("category_description")
    @classmethod
    def normalize_category_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        return normalized or None


class ViewSkillArgs(StrictToolArgs):
    name: str = Field(min_length=1, max_length=64, description="Agent Skill name")
    path: str = Field(default="SKILL.md", max_length=400, description="Optional relative file inside the Skill")
    max_chars: int = Field(default=40_000, ge=100, le=100_000, description="Maximum content characters")


class ManageSkillArgs(StrictToolArgs):
    action: Literal["create", "update", "edit", "delete", "write_file", "remove_file"]
    name: str = Field(min_length=1, max_length=64, description="Skill name")
    content: str = Field(default="", max_length=200_000, description="SKILL.md content")
    path: str = Field(default="", max_length=400, description="Support path")
    file_content: str = Field(default="", max_length=100_000, description="Support content")
    expected_hash: str | None = Field(default=None, min_length=64, max_length=64, description="Preview hash")
    reason: str = Field(default="", max_length=400, description="Reason")
    category: str | None = Field(
        default=None,
        max_length=MAX_SKILL_CATEGORY_CHARS,
        description="Optional category; inherits metadata/sidecar",
    )
    category_description: str | None = Field(
        default=None,
        max_length=240,
        description="New categories",
    )
    when_to_use: list[str] | None = Field(
        default=None,
        max_length=MAX_SKILL_ROUTING_CUES,
        description="1-6 cues unless unclassified",
    )
    avoid_when: list[str] | None = Field(
        default=None,
        max_length=MAX_SKILL_ROUTING_CUES,
        description="Up to 6 tasks to avoid",
    )
    allowed_tools: list[str] | None = Field(
        default=None,
        max_length=64,
        description="Optional adaptation: host tool names this Skill declares it uses; metadata only, never a permission grant.",
    )
    requires_tools: list[str] | None = Field(
        default=None,
        max_length=64,
        description="Optional adaptation: host tool names without which the Skill cannot run; must be a subset of allowed_tools.",
    )

    @field_validator("category", "category_description")
    @classmethod
    def validate_manage_classification_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return " ".join(value.split())

    @field_validator("category")
    @classmethod
    def validate_manage_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_category_id(value, allow_unclassified=True)

    @field_validator("when_to_use", "avoid_when")
    @classmethod
    def validate_manage_routing_cues(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized = [" ".join(item.split()) for item in value]
        if any(not item or len(item) > MAX_SKILL_ROUTING_CUE_CHARS for item in normalized):
            raise ValueError("Skill routing cues must be 1 to 240 characters")
        return list(dict.fromkeys(normalized))

    @field_validator("allowed_tools", "requires_tools")
    @classmethod
    def validate_manage_tool_decls(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized = [" ".join(item.split()) for item in value]
        if any(not item or len(item) > 128 for item in normalized):
            raise ValueError("Skill tool declarations must be non-empty names of at most 128 characters")
        return list(dict.fromkeys(normalized))

    @model_validator(mode="after")
    def validate_manage_classification(self) -> "ManageSkillArgs":
        if self.category_description is not None and not self.category_description:
            self.category_description = None
        if self.category is not None and self.category != "unclassified" and self.when_to_use is not None:
            if not self.when_to_use:
                raise ValueError("when_to_use must include at least one routing cue")
        return self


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


class CreateStoryRelationTypeArgs(StrictToolArgs):
    """Project-scoped custom relationship type definition."""

    label: str = Field(min_length=1, max_length=80, description="Author-facing relationship type name")
    aliases: list[str] = Field(default_factory=list, max_length=20, description="Optional alternate names")
    direction: Literal["directed", "symmetric"] = Field(
        description="Use directed for one-way relations such as parent-to-child; symmetric for mutual relations"
    )
    source_kinds: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Allowed source entity kinds; empty means unrestricted",
    )
    target_kinds: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Allowed target entity kinds; empty means unrestricted",
    )

    @field_validator("label")
    @classmethod
    def validate_relation_type_label(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("relation type label is required")
        return normalized

    @field_validator("aliases", "source_kinds", "target_kinds")
    @classmethod
    def validate_relation_type_lists(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized):
            raise ValueError("relation type list values must be non-empty")
        if any(len(item) > 80 for item in normalized):
            raise ValueError("relation type list value exceeds 80 characters")
        return normalized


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
        description=(
            "Exact story-material proposal IDs from this conversation that the author explicitly approves in the current message. "
            "Committed IDs may be repeated when the current message explicitly retries adoption; they return already_committed without writing again."
        ),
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


class RejectStoryProposalsArgs(StrictToolArgs):
    proposal_ids: list[str] = Field(
        min_length=1,
        max_length=12,
        description=(
            "Exact pending story-material proposal IDs visible in the current project's proposal list that the author explicitly asks to reject or discard."
        ),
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


MAX_CHAPTER_DRAFT_SEGMENT_CHARS = 5_000
MAX_CHAPTER_DRAFT_SEGMENTS = 40
MAX_CHAPTER_DRAFT_CHARS = 200_000


class StageChapterDraftSegmentArgs(StrictToolArgs):
    draft_id: str = Field(min_length=8, max_length=120, description="Stable id shared by all segments of one chapter draft")
    chapter_id: str = Field(min_length=1, max_length=200, description="Canonical chapter receiving the draft")
    segment_index: int = Field(ge=1, le=MAX_CHAPTER_DRAFT_SEGMENTS, description="One-based segment order")
    content: str = Field(min_length=1, max_length=MAX_CHAPTER_DRAFT_SEGMENT_CHARS, description="One complete Markdown segment; keep each call around 3,500–5,000 characters")
    expected_revision_id: str | None = Field(default=None, max_length=200, description="Optional chapter revision read before drafting; the server binds the first segment to the live revision")


class FinalizeChapterDraftArgs(StrictToolArgs):
    draft_id: str = Field(min_length=8, max_length=120, description="Draft id used for every staged segment")
    expected_segment_count: int = Field(ge=1, le=MAX_CHAPTER_DRAFT_SEGMENTS, description="Total number of consecutive segments in the completed draft")


class WriteChapterArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200, description="Chapter id to update")
    content: str | None = Field(default=None, min_length=1, max_length=MAX_CHAPTER_DRAFT_SEGMENT_CHARS, description="Complete Markdown content for a short chapter; for longer chapters, pass draft_id after staging and finalizing segments")
    draft_id: str | None = Field(default=None, min_length=8, max_length=120, description="A finalized session-scoped chapter draft; server assembles the verified segments for the normal author approval preview")
    expected_revision_id: str | None = Field(default=None, max_length=200, description="Optional chapter revision observed by the Agent; the server binds the approved preview revision")
    author_message: str = Field(default="", max_length=240, description="Optional Story Commit message")

    @model_validator(mode="after")
    def validate_content_source(self) -> "WriteChapterArgs":
        if (self.content is None) == (self.draft_id is None):
            raise ValueError("provide exactly one of content or draft_id")
        return self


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
    "agent.delegation",
    "agent.delegation.staged",
    "story.context",
    "story.context.preview",
    "chapter.read",
    "chapter.draft",
    "chapter.edit",
    "story.direction",
    "materials.read",
    "materials.read.entities",
    "materials.read.relationships",
    "materials.read.timeline",
    "materials.read.plot",
    "materials.read.resources",
    "materials.propose",
    "materials.proposal.reject",
    "materials.write",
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
    "story.plot",
    "story.plot.propose",
    "story.style",
    "story.style.propose",
    "workspace.read",
    "workspace.write",
    "workspace.git",
    "workspace.runtime",
    "workspace.command",
    # C4：读回被截断工具结果的原文（按项目/会话隔离，只读本会话已经给出过的内容）。
    "context.artifact",
    "memory.read",
    "memory.write",
    "memory.forget",
    "skills.read",
    "skills.store",
    "skills.write",
    "goal.read",
    "goal.control",
    "conversation",
    "math.calculate",
    "web.search",
    "routing.discovery",
]


class ToolSearchArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=128, pattern=r"\S")
    limit: int = Field(default=4, ge=1, le=6)


class RequestToolCapabilitiesArgs(StrictToolArgs):
    groups: list[ToolCapabilityId] = Field(
        min_length=1,
        max_length=3,
        description="One to three capability group IDs from the Yanxu tool directory",
    )

    @field_validator("groups")
    @classmethod
    def validate_groups(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("capability groups must be distinct")
        return value


class ExternalDiscoveryArgs(RequestToolCapabilitiesArgs):
    """Extended only for registries that need deferred external declarations."""

    groups: list[ToolCapabilityId | Annotated[str, Field(
        pattern=r"^external\.(find|(mcp|plugin)\.[a-zA-Z0-9_-]{1,32}\.(read|propose|write)\.[0-9a-f]{16})$"
    )]] = Field(min_length=1, max_length=3)
    query: str = Field(default="", max_length=96, description="Filter external.find by server, plugin or tool alias")
    offset: int = Field(default=0, ge=0, le=1_000_000, description="Next offset returned by external.find")

    @model_validator(mode="after")
    def separate_search_from_requests(self) -> "ExternalDiscoveryArgs":
        if self.groups != ["external.find"] and ("external.find" in self.groups or self.query or self.offset):
            raise ValueError("Use external.find alone to list tools, then request returned group IDs")
        return self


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
    query: str = Field(
        default="",
        max_length=500,
        description=(
            "Optional lexical filter. Empty returns the most recent active notes, which is "
            "the normal case: the plot layer is a handful of author-confirmed notes, not a corpus."
        ),
    )
    limit: int = Field(default=8, ge=1, le=20, description="Maximum active memories to return")
    record_type: Literal[
        "entity", "fact", "relationship", "event", "thread", "thread_node", "chapter"
    ] | None = Field(
        default=None,
        description="With record_id: only notes that cite this story record.",
    )
    record_id: str | None = Field(default=None, max_length=200)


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


class MemoryRecordRef(StrictToolArgs):
    """One story record a plot note is about; the POV gate judges the note by these."""

    record_type: Literal[
        "entity", "fact", "relationship", "event", "thread", "thread_node", "chapter"
    ]
    record_id: str = Field(min_length=1, max_length=200)


class ProposeAgentMemoryArgs(StrictToolArgs):
    kind: Literal["preference", "workflow", "lesson", "episode", "constraint", "summary"]
    content: str = Field(min_length=1, max_length=20_000, description="Memory content without secrets or hidden reasoning")
    title: str = Field(default="", max_length=240, description="Short memory title")
    summary: str = Field(default="", max_length=2_000, description="Optional bounded memory summary")
    confidence: float = Field(default=0.5, ge=0, le=1, description="Confidence in the proposed memory")
    layer: Literal["plot", "author", "project"] = Field(
        default="plot",
        description=(
            "plot = a candidate plot note; it needs a record reference and passes the POV gate. "
            "author = the author's own voice/preference; effective immediately in every scope. "
            "project = how this book is worked on; effective immediately in author scope only."
        ),
    )
    record_refs: list[MemoryRecordRef] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "Required for layer='plot': the story records this note is about. "
            "A note that cannot point at a record belongs in the project layer instead."
        ),
    )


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


class EntityResourcesArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200, description="Existing entity stable ID")
    up_to_chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Optional chapter ID cutoff; when provided, only deltas up to this chapter are projected",
    )


class MaterialSchemaArgs(StrictToolArgs):
    entity_id: str | None = Field(default=None, min_length=1, max_length=200)
    kind: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_target(self) -> "MaterialSchemaArgs":
        if (self.entity_id is None) == (self.kind is None):
            raise ValueError("provide exactly one of entity_id or kind")
        return self


class MaterialExtensionPropertiesArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200, description="Model-visible material entity ID")
    field_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        description="Optional stable extension field IDs to read; omit to read all applicable properties",
    )
    offset: int = Field(default=0, ge=0, le=2_000, description="Zero-based property offset for paged reads")
    limit: int = Field(default=16, ge=1, le=32, description="Maximum number of extension properties to return")


class CreateMaterialExtensionFieldArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200, description="Model-visible material entity ID")
    label: str = Field(min_length=1, max_length=80, description="Author-facing extension property name")
    value_type: Literal["text", "long_text", "number", "choice", "reference", "boolean"] = Field(
        default="text",
        description="Stored type: text, long_text, number, choice, or reference to another project entity",
    )
    scope: Literal["type", "entity"] = Field(
        default="type",
        description="type creates a reusable field for this material type; entity creates a private field for this entry",
    )
    unit: str | None = Field(default=None, max_length=20, description="Optional unit for a numeric property")
    options: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Choice labels; required for choice fields and forbidden for other types",
    )

    @model_validator(mode="after")
    def validate_definition(self) -> "CreateMaterialExtensionFieldArgs":
        if self.unit is not None and self.value_type != "number":
            raise ValueError("unit is only supported for number extension fields")
        if self.value_type == "choice" and not self.options:
            raise ValueError("choice extension fields require at least one option")
        if self.value_type != "choice" and self.options:
            raise ValueError("options are only supported for choice extension fields")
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
        description=(
            "Short overview only. For a new entity use profile for structured archive fields; for an existing entity, "
            "use write_material_change for a direct author-requested edit or stage_material_change for a reviewable proposal."
        ),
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
    payoff_min_chapter: int | None = Field(default=None, ge=1, le=100_000)
    payoff_max_chapter: int | None = Field(default=None, ge=1, le=100_000)
    payoff_priority: Literal["high", "normal", "low"] | None = None
    thread_kind: Literal["plot", "mystery", "character_arc", "foreshadowing"] | None = None
    source_stamp: str | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("status")
    @classmethod
    def validate_thread_status(cls, value: str | None) -> str | None:
        if value is not None and value not in THREAD_STATUSES:
            raise ValueError("thread status must be one of: open, resolved, dormant, archived")
        return value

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
        description="'book' 只用于全书层面规划；'chapter:<id>' 用于章节蓝图；省略时用本任务绑定的作用域（未绑定章节则为全书）",
    )


class ReadChapterSettlementArgs(StrictToolArgs):
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="章节 ID；省略时使用本任务绑定的章节",
    )


class RunChapterSettlementArgs(StrictToolArgs):
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="章节 ID；省略时使用本任务绑定的章节",
    )


class ProposeCanonFromSettlementArgs(StrictToolArgs):
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="章节 ID；省略时使用本任务绑定的章节",
    )
    settlement_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="可选：指定结算 ID；省略时使用当前有效结算",
    )


class RunChapterSeamReviewArgs(StrictToolArgs):
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="当前章节 ID；省略时使用本任务绑定的章节",
    )
    prev_chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="可选：显式指定要比对的上一章 ID；省略时沿用蓝图承接来源或序列上一章",
    )


class RunBlindReaderReviewArgs(StrictToolArgs):
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="章节 ID；省略时使用本任务绑定的章节",
    )
    persona: Literal[
        "general_first_reader",
        "fanqie_fast_paced",
        "qidian_world_builder",
        "jinjiang_emotion",
        "custom",
    ] = Field(default="general_first_reader", description="预设读者画像")
    custom_persona_note: str | None = Field(
        default=None, max_length=300, description="自定义画像说明（persona=custom 时必填，≤300字）"
    )
    window_chapters: int = Field(default=3, ge=1, le=5, description="读取截至本章的最近 1–5 章正文窗口")


class StageBlueprintProposalArgs(StrictToolArgs):
    scope_key: str | None = Field(
        default=None,
        max_length=220,
        description="'book' 只用于全书层面规划；章节蓝图必须用 'chapter:<id>'，章节不存在时先用 manage_chapter 创建；省略时用本任务绑定的作用域",
    )
    content: dict[str, Any] = Field(
        description=(
            "完整蓝图内容（book 或 chapter 形状）；字段与预算由服务端校验，超限整份拒绝。"
            "全书蓝图支持可选 `style_profile`（pov_distance/sentence_rhythm/default_scene_type/anti_ai_strictness/custom_banned_phrases）"
            "与 `reference_isolation`（forbidden_proper_nouns/template_name）；"
            "章节蓝图支持可选 `summary`（≤500 字章节摘要）、`mentioned_entity_ids`（仅提及未出场人物 ID 列表）、"
            "`scene_beats`（[{id,title,beat_kind,action,outcome,emotion,subtext,active_entity_id,hook_label}]，"
            "保留作者自定义类型，未分类用 scene，也可用 opening、conflict、reveal、hook）、"
            "`continuity`（entry_state/exit_state/inherits_from/transition_mode/transition_note）"
            "与 `plugin_fields`（已启用题材插件声明的扩展字段槽）。"
        ),
    )
    expected_current_hash: str = Field(
        min_length=1,
        max_length=64,
        description="read_blueprint 返回的 content_hash，原样回传",
    )
    expected_adopted_revision_id: str | None = Field(
        default=None,
        max_length=200,
        description="read_blueprint 返回的 target.adopted_revision_id，原样回传（没有采用版本时传 null）",
    )
    expected_book_revision_id: str | None = Field(
        default=None,
        max_length=200,
        description="read_blueprint 返回的 target.book_revision_id，原样回传（没有已采用全书版本时传 null）",
    )

    @field_validator("content")
    @classmethod
    def validate_chapter_cards(cls, content: dict[str, Any]) -> dict[str, Any]:
        # Reject common outline/scene mixups before asking for approval. The
        # domain normalizer otherwise drops text/note from a scene silently.
        for key in ("goals", "outline"):
            items = content.get(key)
            if isinstance(items, list) and any(not isinstance(item, dict) for item in items):
                raise ValueError(f"{key} 每项须为含 id 和 text 的对象，不能用字符串。")
        beats = content.get("scene_beats")
        if isinstance(beats, list) and any(
            isinstance(beat, dict) and ("text" in beat or "note" in beat) for beat in beats
        ):
            raise ValueError("scene_beats 使用 id、title、action、outcome 等字段，不支持 text 或 note。")
        return content


class StageBookSettingsArgs(StageBlueprintProposalArgs):
    scope_key: Literal["book"] = "book"
    content: dict[str, Any] = Field(description=(
        "只提交 read_blueprint 返回的 allowed_fields 中有依据的非空变化。省略项保留，不传 kind。"
        "短语和隔离专名只追加，样稿、清空和删除请作者手工操作。"
    ))


class CompileSceneStyleArgs(StrictToolArgs):
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="可选：章节 ID；提供后会合并本章 style_override 与 scene_beats 场景推理，并受当前 POV 披露范围保护",
    )
    scene_type: Literal["auto", "confrontation", "action", "daily", "investigation", "general"] = Field(
        default="auto",
        description="场景类型：auto 会按章节规划或默认设定自动解析，或显式指定 confrontation/action/daily/investigation/general",
    )
    temporary_override: str = Field(
        default="",
        max_length=400,
        description="可选：本轮/本场戏的临时调音要求",
    )


class CheckProseStyleArgs(StrictToolArgs):
    content: str | None = Field(
        default=None,
        min_length=1,
        max_length=120_000,
        description="待检查的正文或片段；省略时必须提供 chapter_id 读取该章正文",
    )
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="可选：章节 ID；提供后会加载本章规划覆写及登场人物作为专名/数字保护参考",
    )
    scene_type: Literal["auto", "confrontation", "action", "daily", "investigation", "general"] = Field(
        default="auto",
        description="用于对齐检查的场景类型",
    )
    protected_terms: list[str] | None = Field(
        default=None,
        max_length=64,
        description="可选：额外要求在修订中严格保留不变的人物名或关键专名",
    )

    @model_validator(mode="after")
    def validate_source(self) -> "CheckProseStyleArgs":
        if self.content is None and self.chapter_id is None:
            raise ValueError("provide either content or chapter_id")
        return self


class AnalyzeStyleSampleArgs(StrictToolArgs):
    sample_text: str | None = Field(
        default=None,
        min_length=1,
        max_length=60_000,
        description="样本文本片段；与 chapter_id 二选一",
    )
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="用于提取文风指标的章节 ID；与 sample_text 二选一，受当前 POV 披露范围保护",
    )

    @model_validator(mode="after")
    def validate_target(self) -> "AnalyzeStyleSampleArgs":
        if (self.sample_text is None) == (self.chapter_id is None):
            raise ValueError("provide exactly one of sample_text or chapter_id")
        return self


class StageStyleProfileArgs(StrictToolArgs):
    style_profile: dict[str, Any] | None = Field(
        default=None,
        description=(
            "全书文风参数局部补丁（会合并保留现有字段）：可传 pov_distance、sentence_rhythm、default_scene_type、"
            "anti_ai_strictness、dialogue_ratio_hint、custom_banned_phrases、voice_exemplars、contrast_pairs"
        ),
    )
    reference_isolation: dict[str, Any] | None = Field(
        default=None,
        description="拆书防串味隔离词表补丁：可传 template_name、forbidden_proper_nouns、local_replacement_hints、source_analysis_path",
    )
    style_requirements: str | None = Field(
        default=None,
        max_length=20_000,
        description="可选：更新全书蓝图的文字风格要求",
    )
    chapter_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="暂存章节级 style_override 时提供目标章节 ID",
    )
    chapter_style_override: dict[str, Any] | None = Field(
        default=None,
        description="章节级局部文风覆写（pov_distance/sentence_rhythm/default_scene_type/dialogue_ratio_hint/override_note）",
    )
    expected_current_hash: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="可选 CAS 校验指纹；不传时按本次服务端读取的最新规划快照绑定并交由作者审阅采用",
    )

    @model_validator(mode="after")
    def validate_patch(self) -> "StageStyleProfileArgs":
        has_book = any(
            item is not None for item in (self.style_profile, self.reference_isolation, self.style_requirements)
        )
        has_chapter = self.chapter_style_override is not None
        if not has_book and not has_chapter:
            raise ValueError("provide at least one style patch")
        if has_chapter and not self.chapter_id:
            raise ValueError("chapter_style_override requires chapter_id")
        if has_book and has_chapter:
            raise ValueError("stage book style_profile and chapter_style_override separately")
        return self


class DelegateReadonlyAnalysisArgs(StrictToolArgs):
    """模型侧委派一次只读分析（HA05 首版）。

    服务端从**当前任务**推导权限：工具取父任务可见只读工具的交集、资料范围取父任务的可见范围，
    孩子不能写正典、不能改权限、不能执行命令，也不能再委派（只允许一层）。
    """

    instruction: str = Field(
        min_length=1,
        max_length=16_000,
        description="Task brief for the read-only analysis; name what to read first and prefer batched reads.",
    )
    material_refs: list[str] = Field(
        default_factory=list,
        max_length=32,
        description="Material or document ids within the current task scope.",
    )
    tools: list[str] = Field(
        default_factory=list,
        max_length=32,
        description="Optional read-only tools; server intersects task read access and adds readback dependencies.",
    )
    budget: float = Field(
        default=48.0,
        ge=0.5,
        le=64.0,
        description=(
            "Requested model requests from this task's allowance (up to 64 for readonly-analysis and "
            "staged-collaboration, default 48); server grants min(requested, policy cap) and reports "
            "requested/granted/charged. Dispatches including retries are charged; the last grant is for a "
            "sourced conclusion or gaps, with no new reads."
        ),
    )
    story_position_id: str = Field(
        default="",
        max_length=200,
        description="Optional knowledge time for a narrowed viewpoint; required when narrowing from omniscient, must match any existing task time.",
    )
    viewer_entity_id: str = Field(
        default="",
        max_length=200,
        description="Optional narrower viewpoint entity for the child; only narrowing from omniscient is allowed, not switching or widening.",
    )
    role: str = Field(
        default="",
        max_length=80,
        description="Optional concise role label for this subagent (e.g. '事实核查员', '节奏审校编辑').",
    )
    model_tier: Literal["inherit", "fast"] = Field(
        default="inherit",
        description="Model tier: 'inherit' uses the parent model/effort; 'fast' lowers reasoning effort for lightweight checks.",
    )
    custom_agent_id: str = Field(
        default="",
        max_length=120,
        description="Optional project-scoped custom agent id whose model profile and persona preferences apply (never widens tools or scope).",
    )
    target_scope: str = Field(
        default="",
        max_length=120,
        description="Optional target scope key (e.g. 'chapter:<id>', 'entity:<id>', 'blueprint:book') to serialize concurrent staged edits on the same target.",
    )
    subagent_type: str = Field(
        default="",
        max_length=64,
        description="Optional session role from define_subagent, or a listed built-in expert for read-only analysis. Do not combine experts with custom_agent_id.",
    )
    wait: bool = Field(
        default=True,
        description=(
            "If true (default), wait synchronously for the child run to finish before continuing this turn. "
            "If false, dispatch in the background and return immediately; the session wakes up automatically "
            "with a structured completion notification when the child finishes."
        ),
    )


class DefineSubagentArgs(StrictToolArgs):
    """定义会话级可复用的子代理审查/协作角色配置（偏好与工具默认集，不扩大父任务权限）。"""

    name: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9_-]+$",
        description="Slug identifier (1-64 chars, letters/digits/hyphen/underscore), normalized to lowercase.",
    )
    description: str = Field(
        min_length=1,
        max_length=300,
        description="Concise description of when to use this subagent definition.",
    )
    system_prompt: str = Field(
        min_length=1,
        max_length=4_000,
        description="Preferences and review criteria for this subagent (never grants permissions or overrides safety bounds).",
    )
    profile: Literal["readonly-analysis", "staged-collaboration"] = Field(
        default="readonly-analysis",
        description="Allowed delegation profile for this definition.",
    )
    model_tier: Literal["inherit", "fast"] = Field(
        default="inherit",
        description="Default model tier when caller leaves model_tier='inherit'.",
    )
    tools: list[str] = Field(
        default_factory=list,
        max_length=32,
        description="Optional default tool subset; always intersected with parent visible tools at dispatch time.",
    )

    @field_validator("name", mode="before")
    @classmethod
    def _normalize_subagent_name(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class DelegateStagedTaskArgs(DelegateReadonlyAnalysisArgs):
    """模型侧委派一次协作子代理（可读取资料并暂存草稿/待审提案，不能写正典或再委派）。"""

    instruction: str = Field(
        min_length=1,
        max_length=16_000,
        description="Task brief for the staged-collaboration subagent; specify what to read and which draft/proposals to stage.",
    )
    tools: list[str] = Field(
        default_factory=list,
        max_length=32,
        description="Optional read-only and safe staging tools; server intersects task access, authorization mode, and allowed propose categories.",
    )


class ContinueChildRunArgs(StrictToolArgs):
    """受控续跑一条已终态（succeeded/failed）的子任务：复用其 RB01 归档与原边界，不改写旧行。"""

    child_run_id: str = Field(
        min_length=1,
        max_length=120,
        description="Terminal child_run_id in the same project and session to continue from.",
    )
    instruction: str = Field(
        min_length=1,
        max_length=16_000,
        description="Follow-up brief building on the prior child's findings and archive.",
    )
    budget: float = Field(
        default=24.0,
        ge=1.0,
        le=64.0,
        description="Requested model requests for the continuation run (up to 64, default 24).",
    )
    model_tier: Literal["inherit", "fast"] = Field(
        default="inherit",
        description="Optional model tier override for the continuation run.",
    )
    wait: bool = Field(
        default=True,
        description=(
            "If true (default), wait synchronously for the continuation to finish. "
            "If false, run in the background and wake up the session automatically when finished."
        ),
    )


class SendSubagentMessageArgs(StrictToolArgs):
    """向当前会话中的子代理发送补充指令（运行中实时注入；已终态则无缝续跑）。"""

    child_run_id: str = Field(
        min_length=1,
        max_length=120,
        description="Target child_run_id in the same project and session.",
    )
    message: str = Field(
        min_length=1,
        max_length=4_000,
        description="Steering instruction for an active child, or follow-up brief for a succeeded/failed child.",
    )
    wait: bool = Field(
        default=False,
        description="Only applies when waking a terminal child via continuation (default false = background).",
    )
    budget: float = Field(
        default=24.0,
        ge=1.0,
        le=64.0,
        description="Requested model requests when waking a terminal child (up to 64, default 24).",
    )


class ManageSubagentsArgs(StrictToolArgs):
    """父代理管理当前会话中的子代理（列出安全投影状态、取消指定子代理或全部活跃子代理）。"""

    action: Literal["list", "cancel", "cancel_all"] = Field(
        description="Management action scoped to the current project and session.",
    )
    child_run_ids: list[str] = Field(
        default_factory=list,
        max_length=16,
        description="Required non-empty list of child_run_id values when action='cancel'.",
    )

    @model_validator(mode="after")
    def _validate_child_ids(self) -> "ManageSubagentsArgs":
        if self.action == "cancel":
            cleaned = [str(item).strip() for item in self.child_run_ids if str(item).strip()]
            if not cleaned:
                raise ValueError("child_run_ids is required when action='cancel'")
            self.child_run_ids = cleaned
        return self


class StageMaterialChangeArgs(StrictToolArgs):
    """资料候选的模型侧输入：只有目标、来源版本、候选内容与理由。

    项目、Provider、模型由服务端决定；通用档案字段用稳定 builtin:<field> 身份。
    候选只暂存，名称/简介/预设档案、已有扩展属性值和新属性（字段定义及初始值）最终都由作者选择是否采用。
    """

    entity_id: str = Field(max_length=200, description="Target material entity id")
    effective_position_id: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "Optional explicit story position where the changed field values take effect. "
            "Use only after reading the project's positions; never infer from chapter number or calendar label. "
            "When absent, the write updates the current projection without asserting a historical point."
        ),
    )
    source_revision: str | None = Field(
        default=None,
        max_length=200,
        description="Revision the model saw; the server binds the stored revision and refuses a stale one",
    )
    changes: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Bounded change: name, summary, profile keyed by builtin:<field> IDs returned by get_material_schema, "
            "extension_values keyed by field IDs returned by get_material_extension_properties, or new_attribute_suggestions. "
            "Use profile for built-in dossier fields; extension_values to update existing custom fields; "
            "summary is only the short overview. If a needed fact is not one of those built-in profile fields, "
            "propose a custom field as {name, kind, value, note}; kind is text, long_text, or number, and value is "
            "the proposed initial value (for example, {name: '修为', kind: 'text', value: '筑基期'}). The field "
            "definition and value remain staged until the author adopts them."
        ),
    )
    reason: str = Field(default="", max_length=500, description="Why the candidate is proposed")


class WriteMaterialChangeArgs(StageMaterialChangeArgs):
    """Direct author-requested updates to built-in and existing extension fields."""

    reason: str = Field(default="", max_length=500, description="Why this author-requested change is needed")
    changes: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Allowed top-level keys ONLY: name, summary, profile, extension_values. "
            "Every builtin:<field> ID from get_material_schema MUST be nested inside changes.profile — "
            "do NOT place builtin:* keys at the top level of changes. "
            "Example: {\"summary\": \"...\", \"profile\": {\"builtin:goals\": \"...\"}, "
            "\"extension_values\": {\"<field_id>\": \"...\"}}. "
            "Use extension_values keyed by field IDs from get_material_extension_properties (null clears an extension value). "
            "Adding an extension field definition uses create_material_extension_field and its separate high-risk approval."
        ),
    )

    @field_validator("changes")
    @classmethod
    def reject_custom_field_suggestions(cls, value: dict[str, Any]) -> dict[str, Any]:
        if "new_attribute_suggestions" in value:
            raise ValueError("custom field definitions require stage_material_change for author review")
        return value


class ReadMaterialStateAtPositionArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200)
    position_id: str = Field(min_length=1, max_length=200)


class QueryStoryStateArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200)
    position_id: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=4_096)


class TraceStoryEvidenceArgs(StrictToolArgs):
    reference: dict[str, Any]

    @field_validator("reference")
    @classmethod
    def validate_reference(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_nested_payload(value)
        if serialized_size(value) > 16_000:
            raise ValueError("evidence reference exceeds the tool argument limit")
        return value


class AnalyzeStoryChangeArgs(StrictToolArgs):
    record_type: str = Field(min_length=1, max_length=80)
    record_id: str = Field(min_length=1, max_length=200)
    depth: int = Field(default=1, ge=1, le=2)
    node_limit: int = Field(default=100, ge=1, le=100)
    edge_limit: int = Field(default=200, ge=1, le=200)


class StageStoryChangesetArgs(StrictToolArgs):
    actions: list[dict[str, Any]] = Field(min_length=1, max_length=16)
    workflow_run_id: str | None = Field(default=None, min_length=1, max_length=200)
    workflow_batch_id: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("actions")
    @classmethod
    def validate_actions(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _validate_nested_payload(value)
        return value

    @model_validator(mode="after")
    def validate_request_budget(self) -> "StageStoryChangesetArgs":
        if (self.workflow_run_id is None) != (self.workflow_batch_id is None):
            raise ValueError("workflow_run_id and workflow_batch_id must be supplied together")
        request = {"schema_version": "story-engine.v1", "actions": self.actions}
        try:
            encoded = json.dumps(
                request, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise ValueError("story changeset actions must contain JSON values only") from exc
        if len(encoded) > 65_536:
            raise ValueError("story changeset request exceeds 65,536 UTF-8 bytes")
        return self


class ValidateStoryChangesetArgs(StrictToolArgs):
    proposal_id: str = Field(min_length=1, max_length=200)


class WriteStoryTimeModelArgs(StrictToolArgs):
    calendar_name: str = Field(default="", max_length=160)
    era_name: str = Field(default="", max_length=160)
    smallest_unit: str = Field(default="", max_length=160)
    conventions: dict[str, Any] = Field(default_factory=dict)
    expected_revision_id: str = Field(min_length=1, max_length=40)
    commit_message: str = Field(default="更新故事时间约定", max_length=240)

    @field_validator("conventions")
    @classmethod
    def validate_conventions(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_nested_payload(value)
        if serialized_size(value) > 20_000:
            raise ValueError("story time conventions exceed the aggregate tool argument limit")
        return value


class CreateStoryPositionArgs(StrictToolArgs):
    label: str = Field(min_length=1, max_length=300)
    calendar_label: str = Field(default="", max_length=300)
    chapter_id: str | None = Field(default=None, max_length=200)
    metadata: dict[str, Any] = Field(default_factory=dict)
    commit_message: str = Field(default="登记故事位置", max_length=240)

    @field_validator("metadata")
    @classmethod
    def validate_position_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_nested_payload(value)
        if serialized_size(value) > 20_000:
            raise ValueError("story position metadata exceeds the aggregate tool argument limit")
        return value


class AddStoryPositionPrecedenceArgs(StrictToolArgs):
    before_position_id: str = Field(min_length=1, max_length=200)
    after_position_id: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=500)
    commit_message: str = Field(default="登记故事位置先后", max_length=240)


class WriteEntityChangeArgs(StageEntityChangeArgs):
    """Immediate author-authorized entity write; deletes remain proposal-only."""

    action: Literal["create", "update"]


class WriteRelationshipChangeArgs(StageRelationshipChangeArgs):
    """Immediate author-authorized relationship write; deletes remain proposal-only."""

    action: Literal["create", "update"]


class WriteFactChangeArgs(StageFactChangeArgs):
    """Immediate author-authorized fact write; deletes remain proposal-only."""

    action: Literal["create", "update"]


class WriteThreadChangeArgs(StageThreadChangeArgs):
    """Immediate author-authorized story-thread write; deletes remain proposal-only."""

    action: Literal["create", "update"]


class CreateGoalArgs(StrictToolArgs):
    """Arguments for creating one persisted session goal."""

    objective: str = Field(min_length=1, max_length=4000, description="Concrete objective")
    max_rounds: int | None = Field(default=None, ge=1, le=64, description="Optional round bound")


class GetGoalArgs(StrictToolArgs):
    """No arguments; identity comes from the current Agent session."""


class UpdateGoalArgs(StrictToolArgs):
    """Arguments for controlling the current session goal."""

    action: str = Field(pattern=r"^(edit|pause|resume|complete|blocked|cancel)$")
    objective: str | None = Field(default=None, max_length=4000)
    summary: str | None = Field(default=None, max_length=8000)
    blocked_reason: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=1)
