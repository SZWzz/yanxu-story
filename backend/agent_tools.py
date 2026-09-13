"""The single model-visible StoryIDE tool registry for Agent Runtime runs."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_ai import RunContext

from .agent_policy import AgentPolicy, AgentPolicyError, normalize_tool_arguments


Permission = Literal["read", "generate", "propose", "mutate", "author_action"]


class EmptyToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchProjectArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(default="", max_length=500)
    limit: int = Field(default=20, ge=1, le=100)


class StoryEntitiesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=80)
    query: str | None = Field(default=None, max_length=500)
    status: str | None = Field(default="active", max_length=40)
    limit: int = Field(default=50, ge=1, le=200)


class StoryRelationshipsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str | None = Field(default=None, max_length=200)
    source_entity_id: str | None = Field(default=None, max_length=200)
    target_entity_id: str | None = Field(default=None, max_length=200)
    relation_type: str | None = Field(default=None, max_length=100)
    status: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=100, ge=1, le=200)


class StoryFactsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str | None = Field(default=None, max_length=200)
    predicate: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=100, ge=1, le=200)


class StoryThreadsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str | None = Field(default=None, max_length=40)
    query: str | None = Field(default=None, max_length=500)
    limit: int = Field(default=100, ge=1, le=200)


class GraphContextArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: str = Field(default="unified", max_length=80)
    node_types: list[str] = Field(default_factory=list, max_length=30)
    edge_types: list[str] = Field(default_factory=list, max_length=30)
    tag: str | None = Field(default=None, max_length=120)
    root: str | None = Field(default=None, max_length=200)
    depth: int = Field(default=1, ge=1, le=5)
    query: str = Field(default="", max_length=500)
    limit: int = Field(default=200, ge=1, le=1_000)


class ChapterContractArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter_id: str | None = Field(default=None, max_length=200)
    note_path: str | None = Field(default=None, max_length=500)


class SettingDocumentsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paths: list[str] = Field(default_factory=list, max_length=10)


class TaskStatusArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=200)


class WorkflowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter_id: str | None = Field(default=None, max_length=200)


class SettingGenerationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(default="", max_length=500)
    instruction: str = Field(default="", max_length=4_000)
    max_tokens: int | None = Field(default=None, ge=1, le=16_000)


class CardGenerationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter_id: str | None = Field(default=None, max_length=200)
    count: int = Field(default=3, ge=1, le=5)
    instruction: str = Field(default="", max_length=4_000)


class NarrativeGenerationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter_id: str | None = Field(default=None, max_length=200)
    card_set_id: str | None = Field(default=None, max_length=200)
    selected_card_id: str | None = Field(default=None, max_length=200)
    instruction: str = Field(default="", max_length=4_000)
    max_tokens: int | None = Field(default=None, ge=1, le=16_000)


@dataclass(frozen=True)
class AgentToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    permission: Permission
    model_visible: bool
    requires_confirmation: bool
    sequential: bool
    project_scoped: bool = True
    max_result_chars: int = 20_000
    supports_idempotency: bool = False


TOOL_SPECS: dict[str, AgentToolSpec] = {
    "get_current_context": AgentToolSpec(
        "get_current_context", "Read the current project context and retrieval provenance.", EmptyToolArgs, "read", True, False, False
    ),
    "search_project": AgentToolSpec(
        "search_project", "Search project documents and story knowledge.", SearchProjectArgs, "read", True, False, False
    ),
    "get_story_entities": AgentToolSpec(
        "get_story_entities", "Read project-scoped story entities.", StoryEntitiesArgs, "read", True, False, False
    ),
    "get_story_relationships": AgentToolSpec(
        "get_story_relationships", "Read project-scoped story relationships.", StoryRelationshipsArgs, "read", True, False, False
    ),
    "get_story_facts": AgentToolSpec(
        "get_story_facts", "Read project-scoped story facts.", StoryFactsArgs, "read", True, False, False
    ),
    "get_story_threads": AgentToolSpec(
        "get_story_threads", "Read project-scoped story threads.", StoryThreadsArgs, "read", True, False, False
    ),
    "get_graph_context": AgentToolSpec(
        "get_graph_context", "Read the unified story graph.", GraphContextArgs, "read", True, False, False
    ),
    "get_chapter_contract": AgentToolSpec(
        "get_chapter_contract", "Read a chapter revision and contract.", ChapterContractArgs, "read", True, False, False
    ),
    "get_setting_documents": AgentToolSpec(
        "get_setting_documents", "Read canonical setting Markdown metadata.", SettingDocumentsArgs, "read", True, False, False
    ),
    "get_task_status": AgentToolSpec(
        "get_task_status", "Read the status of an existing narrative task.", TaskStatusArgs, "read", True, False, False
    ),
    "plan_workflow": AgentToolSpec(
        "plan_workflow", "Plan the author-controlled narrative workflow for the current chapter.", WorkflowArgs, "generate", True, False, True
    ),
    "generate_setting_candidates": AgentToolSpec(
        "generate_setting_candidates", "Queue a durable project-setting generation task.", SettingGenerationArgs, "generate", True, False, True
    ),
    "draw_cards": AgentToolSpec(
        "draw_cards", "Create a bounded, reviewable narrative card set for the current chapter.", CardGenerationArgs, "generate", True, False, True
    ),
    "generate_direction": AgentToolSpec(
        "generate_direction", "Queue a durable narrative-direction generation task.", NarrativeGenerationArgs, "generate", True, False, True
    ),
    "generate_outline": AgentToolSpec(
        "generate_outline", "Queue a durable chapter-outline generation task.", NarrativeGenerationArgs, "generate", True, False, True
    ),
    "generate_draft": AgentToolSpec(
        "generate_draft", "Queue a durable staged-draft generation task.", NarrativeGenerationArgs, "generate", True, False, True
    ),
    "review_continuity": AgentToolSpec(
        "review_continuity", "Queue a durable continuity-review task.", NarrativeGenerationArgs, "generate", True, False, True
    ),
}

GENERATION_TOOL_NAMES = frozenset(
    {
        "plan_workflow",
        "generate_setting_candidates",
        "draw_cards",
        "generate_direction",
        "generate_outline",
        "generate_draft",
        "review_continuity",
    }
)


def truncate_tool_result(result: Any, *, max_chars: int = 20_000) -> Any:
    """Return a bounded result while preserving a valid structured object."""

    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(encoded) <= max_chars:
        return result
    summary: dict[str, Any] = {
        "truncated": True,
        "original_length": len(encoded),
        "summary": "工具结果已裁剪；请缩小查询范围后继续读取。",
    }
    if isinstance(result, Mapping):
        summary["keys"] = [str(key) for key in list(result)[:50]]
        for key in ("project_id", "query", "filters", "retrieval", "reranker"):
            if key in result:
                summary[key] = result[key]
    elif isinstance(result, (list, tuple)):
        summary["item_count"] = len(result)
    return summary


class AgentToolRegistry:
    """Validate and execute one run's tools with immutable server context."""

    def __init__(
        self,
        *,
        service: Any,
        context: Mapping[str, Any],
        policy: AgentPolicy,
        notes_root: str | Path | None = None,
        runtime_store: Any = None,
    ) -> None:
        self.service = service
        self.context = dict(context)
        self.policy = policy
        self.notes_root = Path(notes_root).expanduser().resolve() if notes_root else None
        self.runtime_store = runtime_store
        self.policy.assert_project(str(self.context.get("project_id") or policy.project_id))

    def spec(self, tool_name: str) -> AgentToolSpec:
        try:
            return TOOL_SPECS[tool_name]
        except KeyError as exc:
            raise AgentPolicyError(f"unsupported or hidden agent tool: {tool_name}", "unsupported_tool") from exc

    def validate(self, tool_name: str, arguments: Mapping[str, Any]) -> tuple[AgentToolSpec, dict[str, Any]]:
        spec = self.spec(tool_name)
        if not spec.model_visible:
            raise AgentPolicyError(f"tool is not model-visible: {tool_name}", "tool_not_visible")
        normalized = normalize_tool_arguments(arguments)
        try:
            parsed = spec.args_model.model_validate(normalized)
        except ValidationError as exc:
            fields = ", ".join(str(error.get("loc", ["argument"])[0]) for error in exc.errors())
            raise AgentPolicyError(f"invalid arguments for {tool_name}: {fields}", "invalid_tool_arguments") from exc
        return spec, parsed.model_dump(exclude_none=True)

    def execute(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
        *,
        tool_call_id: str | None = None,
        tool_call_approved: bool = False,
    ) -> dict[str, Any]:
        spec, validated = self.validate(tool_name, arguments)
        self.policy.before_tool(spec.name, validated)
        server_context = dict(self.context)
        server_context["project_id"] = self.policy.project_id
        try:
            if tool_name in GENERATION_TOOL_NAMES:
                from .agent_generation import AgentGenerationService

                result = AgentGenerationService(
                    service=self.service,
                    context=server_context,
                    policy=self.policy,
                    notes_root=self.notes_root,
                    runtime_store=self.runtime_store,
                    tool_call_id=tool_call_id,
                ).execute(tool_name, validated)
            elif tool_name == "get_setting_documents":
                result = self._get_setting_documents(validated)
            elif tool_name == "get_chapter_contract":
                result = self._get_chapter_contract(validated)
            elif tool_name == "get_task_status":
                # The model sees a non-authoritative task_id. The server maps
                # it to the existing legacy task lookup only after validation.
                result = self.service.run_tool(tool_name, {"run_id": validated["task_id"]}, server_context)
            else:
                result = self.service.run_tool(tool_name, validated, server_context)
        except AgentPolicyError:
            raise
        bounded = truncate_tool_result(result, max_chars=spec.max_result_chars)
        self.policy.after_tool(spec.name, validated, bounded)
        if isinstance(bounded, dict):
            bounded.setdefault("project_id", self.policy.project_id)
            if str(bounded.get("project_id") or self.policy.project_id) != self.policy.project_id:
                raise AgentPolicyError("tool result crossed project scope", "project_scope_mismatch")
            return bounded
        return {"project_id": self.policy.project_id, "value": bounded}

    def _get_chapter_contract(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        store = getattr(self.service, "project_store", None)
        if store is None:
            raise AgentPolicyError("story project is not available", "project_not_open")
        chapter_id = str(arguments.get("chapter_id") or "").strip()
        note_path = str(arguments.get("note_path") or "").strip().replace("\\", "/")
        chapter = store.get_chapter(chapter_id) if chapter_id else None
        if chapter is None and note_path:
            chapter = next((item for item in store.list_chapters() if item.get("note_path") == note_path), None)
        if chapter is None:
            raise AgentPolicyError("chapter not found", "chapter_not_found")
        return {
            "project_id": self.policy.project_id,
            "chapter": {
                "id": chapter.get("id"),
                "note_path": chapter.get("note_path"),
                "title": chapter.get("title"),
                "status": chapter.get("status"),
                "pov_entity_id": chapter.get("pov_entity_id"),
                "participant_entity_ids": chapter.get("participant_entity_ids", []),
                "contract": chapter.get("contract", {}),
                "current_revision_id": chapter.get("current_revision_id"),
                "updated_at": chapter.get("updated_at"),
            },
        }

    def _get_setting_documents(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        store = getattr(self.service, "project_store", None)
        if store is None:
            raise AgentPolicyError("story project is not available", "project_not_open")
        from .story_knowledge import read_story_rule_documents

        payload = read_story_rule_documents(self.notes_root or store.vault_root, self.policy.project_id)
        documents = dict(payload.get("documents") or {})
        requested = [str(path).replace("\\", "/") for path in arguments.get("paths", [])]
        if requested:
            allowed = {"人物.md", "世界.md", "关系.md", "故事线.md"}
            invalid = sorted(set(requested) - allowed)
            if invalid:
                raise AgentPolicyError("setting document path is not allowed", "invalid_document_path")
            documents = {
                key: value
                for key, value in documents.items()
                if str(value.get("path") or key) in requested or key in requested
            }
        return {
            "project_id": self.policy.project_id,
            "format_version": payload.get("format_version"),
            "documents": documents,
            "summary": {
                key: value.get("status")
                for key, value in documents.items()
                if isinstance(value, Mapping)
            },
        }


def register_pydantic_tools(agent: Any) -> None:
    """Register the ten read tools on a PydanticAI ``Agent`` instance."""

    def registry(ctx: Any) -> AgentToolRegistry:
        value = getattr(ctx, "deps", None)
        if not isinstance(value, AgentToolRegistry):
            raise AgentPolicyError("runtime tool dependencies are missing", "runtime_dependencies_missing")
        return value

    @agent.tool
    def get_current_context(ctx: RunContext[AgentToolRegistry]) -> dict[str, Any]:
        return registry(ctx).execute("get_current_context", {})

    @agent.tool
    def search_project(ctx: RunContext[AgentToolRegistry], query: str = "", limit: int = 20) -> dict[str, Any]:
        return registry(ctx).execute("search_project", {"query": query, "limit": limit})

    @agent.tool
    def get_story_entities(
        ctx: RunContext[AgentToolRegistry],
        entity_id: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        status: str | None = "active",
        limit: int = 50,
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "get_story_entities",
            {"entity_id": entity_id, "kind": kind, "query": query, "status": status, "limit": limit},
        )

    @agent.tool
    def get_story_relationships(
        ctx: RunContext[AgentToolRegistry],
        entity_id: str | None = None,
        source_entity_id: str | None = None,
        target_entity_id: str | None = None,
        relation_type: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "get_story_relationships",
            {
                "entity_id": entity_id,
                "source_entity_id": source_entity_id,
                "target_entity_id": target_entity_id,
                "relation_type": relation_type,
                "status": status,
                "limit": limit,
            },
        )

    @agent.tool
    def get_story_facts(
        ctx: RunContext[AgentToolRegistry],
        entity_id: str | None = None,
        predicate: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "get_story_facts",
            {"entity_id": entity_id, "predicate": predicate, "status": status, "limit": limit},
        )

    @agent.tool
    def get_story_threads(
        ctx: RunContext[AgentToolRegistry],
        status: str | None = None,
        query: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "get_story_threads", {"status": status, "query": query, "limit": limit}
        )

    @agent.tool
    def get_graph_context(
        ctx: RunContext[AgentToolRegistry],
        view: str = "unified",
        node_types: list[str] | None = None,
        edge_types: list[str] | None = None,
        tag: str | None = None,
        root: str | None = None,
        depth: int = 1,
        query: str = "",
        limit: int = 200,
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "get_graph_context",
            {
                "view": view,
                "node_types": node_types or [],
                "edge_types": edge_types or [],
                "tag": tag,
                "root": root,
                "depth": depth,
                "query": query,
                "limit": limit,
            },
        )

    @agent.tool
    def get_chapter_contract(
        ctx: RunContext[AgentToolRegistry], chapter_id: str | None = None, note_path: str | None = None
    ) -> dict[str, Any]:
        return registry(ctx).execute("get_chapter_contract", {"chapter_id": chapter_id, "note_path": note_path})

    @agent.tool
    def get_setting_documents(ctx: RunContext[AgentToolRegistry], paths: list[str] | None = None) -> dict[str, Any]:
        return registry(ctx).execute("get_setting_documents", {"paths": paths or []})

    @agent.tool
    def get_task_status(ctx: RunContext[AgentToolRegistry], task_id: str) -> dict[str, Any]:
        return registry(ctx).execute("get_task_status", {"task_id": task_id})

    @agent.tool(sequential=True)
    def plan_workflow(ctx: RunContext[AgentToolRegistry], chapter_id: str | None = None) -> dict[str, Any]:
        return registry(ctx).execute(
            "plan_workflow",
            {"chapter_id": chapter_id},
            tool_call_id=ctx.tool_call_id,
            tool_call_approved=ctx.tool_call_approved,
        )

    @agent.tool(sequential=True)
    def generate_setting_candidates(
        ctx: RunContext[AgentToolRegistry],
        query: str = "",
        instruction: str = "",
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "generate_setting_candidates",
            {"query": query, "instruction": instruction, "max_tokens": max_tokens},
            tool_call_id=ctx.tool_call_id,
            tool_call_approved=ctx.tool_call_approved,
        )

    @agent.tool(sequential=True)
    def draw_cards(
        ctx: RunContext[AgentToolRegistry],
        chapter_id: str | None = None,
        count: int = 3,
        instruction: str = "",
    ) -> dict[str, Any]:
        return registry(ctx).execute(
            "draw_cards",
            {"chapter_id": chapter_id, "count": count, "instruction": instruction},
            tool_call_id=ctx.tool_call_id,
            tool_call_approved=ctx.tool_call_approved,
        )

    def _register_generation_tool(agent_tool_name: str, function_name: str) -> None:
        def generation_tool(
            ctx: RunContext[AgentToolRegistry],
            chapter_id: str | None = None,
            card_set_id: str | None = None,
            selected_card_id: str | None = None,
            instruction: str = "",
            max_tokens: int | None = None,
        ) -> dict[str, Any]:
            return registry(ctx).execute(
                agent_tool_name,
                {
                    "chapter_id": chapter_id,
                    "card_set_id": card_set_id,
                    "selected_card_id": selected_card_id,
                    "instruction": instruction,
                    "max_tokens": max_tokens,
                },
                tool_call_id=ctx.tool_call_id,
                tool_call_approved=ctx.tool_call_approved,
            )

        generation_tool.__name__ = function_name
        generation_tool.__qualname__ = function_name
        agent.tool(generation_tool, name=function_name, sequential=True)

    _register_generation_tool("generate_direction", "generate_direction")
    _register_generation_tool("generate_outline", "generate_outline")
    _register_generation_tool("generate_draft", "generate_draft")
    _register_generation_tool("review_continuity", "review_continuity")


__all__ = [
    "AgentToolRegistry",
    "AgentToolSpec",
    "GENERATION_TOOL_NAMES",
    "TOOL_SPECS",
    "register_pydantic_tools",
    "truncate_tool_result",
]
