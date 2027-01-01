"""Provider-facing families of built-in operations.

The harness still records, validates, approves and executes individual tools.
Only the adapter translates the current request's declarations and replies.
External contracts pass through unchanged. Standalone tools keep their names.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

from ..agent_core.types import AssistantMessage, ToolCall, ToolDeclaration

# Keep reading, staging, direct mutation and author approval separate. This
# table assigns wire names only. No entry makes a tool available to a request.
_FAMILIES = {
    "yx_context": "get_current_context preview_story_context search_story_context open_story_knowledge "
                  "get_agent_runtime suggest_creation_step",
    "yx_goal": "create_goal update_goal",
    "yx_skills_read": "list_skills view_skill inspect_attached_skill_archive skill_store_search skill_store_inspect",
    "yx_skills_manage": "manage_skill install_attached_skill_archive",
    "yx_workspace_read": "list_directory read_file read_document search_files git_status git_diff",
    "yx_workspace_write": "write_file apply_patch",
    "yx_research": "calculate web_search web_fetch artifact.read",
    "yx_memory_read": "search_agent_memory get_agent_memory search_agent_history open_agent_history",
    "yx_story_read": "search_story get_story_project get_story_rules get_material_schema get_material_detail "
                     "get_material_extension_properties analyze_chapter_semantics find_story_semantic_references list_story_audits "
                     "list_story_findings list_story_commits diff_story_commit list_story_diagnostics "
                     "list_pending_proposals list_story_setting_candidates list_story_narrative_runs get_story_narrative_run",
    "yx_materials_read": "list_story_entities get_story_entity get_entity_resources get_story_graph "
                         "list_story_relationships list_story_relation_types get_story_relationship",
    "yx_timeline_read": "get_story_time_model get_material_state_at_position query_story_state",
    "yx_plot_read": "list_story_facts get_story_fact list_story_threads get_story_thread "
                    "trace_story_evidence analyze_story_change validate_story_changeset "
                    "read_plot_graph read_plot_node get_plot_changes validate_plot_graph",
    "yx_materials_stage": "stage_entity_change stage_relationship_change stage_fact_change stage_material_change "
                          "stage_thread_change stage_story_changeset",
    "yx_materials_write": "write_entity_change write_relationship_change write_fact_change write_material_change "
                          "write_thread_change create_story_relation_type create_material_extension_field "
                          "write_story_time_model create_story_position add_story_position_precedence",
    "yx_chapter_read": "list_story_chapters read_chapter",
    "yx_blueprint_read": "read_blueprint read_chapter_settlement compile_scene_style check_prose_style analyze_style_sample",
    "yx_chapter_write": "write_chapter manage_chapter refactor_story_semantics",
    "yx_chapter_stage": "stage_chapter_draft_segment finalize_chapter_draft stage_blueprint_proposal "
                        "run_chapter_settlement propose_canon_from_settlement stage_style_profile "
                        "stage_plot_graph propose_plot_patch request_plot_confirmation",
    "yx_review": "run_blind_reader_review run_chapter_seam_review create_story_audit",
    "yx_delivery_read": "list_story_deliveries get_story_delivery preview_story_delivery",
    "yx_narrative_run": "create_story_narrative_run run_story_narrative create_story_setting_run",
    "yx_team": "define_subagent continue_child_run send_subagent_message manage_subagents",
}
_FAMILY = {op: family for family, members in _FAMILIES.items() for op in members.split()}
_STANDALONE = frozenset({
    "creative_workflow",
    "get_goal", "run_bash", "propose_agent_memory", "forget_agent_memory", "apply_story_proposals",
    "reject_story_proposals", "create_story_delivery", "ask_story_direction", "ask_user_question",
    "request_tool_capabilities", "tool_search", "delegate_readonly_analysis", "delegate_staged_task",
})


def _family(name: str, workflow: bool) -> str | None:
    # Keep the workflow's native name without increasing the full wire
    # catalog. Only the goal reader joins context, never a goal mutation.
    # Legacy turns retain their original declarations and history encoding.
    if workflow and name == "get_goal":
        return "yx_context"
    return _FAMILY.get(name)


def matches_compact_operation(family: str, op: str, *, workflow: bool) -> bool:
    """Recognize a historical wire pair for diagnostics, never for dispatch."""
    return _family(op, workflow) == family


@dataclass(frozen=True)
class ToolProjection:
    declarations: tuple[ToolDeclaration, ...]
    members: dict[str, tuple[str, ...]]
    passthrough: frozenset[str] | None = None

    def encode(self, name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        family = _family(name, self.passthrough is not None and "creative_workflow" in self.passthrough)
        # Tool-use history survives removal from the next batch. Re-render the
        # same operation even when it is no longer available for new calls.
        if family and self.passthrough is not None and not {name, family} & self.passthrough:
            return family, {**arguments, "op": name}
        return name, arguments

    def decode(self, name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if name not in self.members:
            return name, arguments
        op = arguments.get("op")
        if not isinstance(op, str) or op not in self.members[name]:
            raise ValueError("undeclared operation in tool family")
        return op, {k: v for k, v in arguments.items() if k != "op"}

    def history(self, messages: list[Any]) -> list[Any]:
        if self.passthrough is None:
            return messages
        projected = []
        for message in messages:
            if isinstance(message, AssistantMessage):
                blocks = []
                for block in message.content:
                    if isinstance(block, ToolCall):
                        name, args = self.encode(block.name, block.arguments)
                        block = replace(block, name=name, arguments=args)
                    blocks.append(block)
                message = replace(message, content=blocks)
            projected.append(message)
        return projected


def _field(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Remove Pydantic presentation metadata, retaining types, bounds and enums."""
    result = {k: v for k, v in schema.items() if k not in {"title", "default", "description"}}
    for key in ("properties", "$defs"):
        if key in result:
            result[key] = {k: _field(v) for k, v in result[key].items()}
    if isinstance(result.get("items"), Mapping):
        result["items"] = _field(result["items"])
    if result.get("additionalProperties") is True:
        del result["additionalProperties"]  # JSON Schema default
    if "anyOf" in result:
        variants = [_field(v) for v in result["anyOf"]]
        if (len(variants) == 2 and variants[1] == {"type": "null"} and len(result) == 1
                and isinstance(variants[0].get("type"), str) and not {"enum", "const"} & variants[0].keys()):
            return {**variants[0], "type": [variants[0]["type"], "null"]}
        result["anyOf"] = variants
    return result


def _covers(wider: dict, narrower: dict) -> bool:
    """A shared field needs no second anyOf arm for a stricter bound or non-null subtype."""
    if "type" not in wider or "type" not in narrower:
        return False
    for key, value in wider.items():
        if key not in narrower:
            return False
        other = narrower[key]
        if value == other:
            continue
        if key == "type" and isinstance(value, list) and other in value:
            continue
        if key in ("maximum", "maxLength", "maxItems") and other <= value:
            continue
        if key in ("minimum", "minLength", "minItems") and other >= value:
            continue
        return False
    return True


def _union(options: list[dict]) -> dict:
    arms = [opt for opt in options if not any(_covers(alt, opt) for alt in options if alt != opt)]
    return arms[0] if len(arms) == 1 else {"anyOf": arms}


def _plot_branches(tools: list[ToolDeclaration], properties: dict) -> list[dict]:
    """Keep prose strings and blueprint objects out of the plot snapshot contract."""
    plots = [t for t in tools if t.name in ("stage_plot_graph", "propose_plot_patch")]
    if not plots:
        return []
    branches = []
    no_scenes = {"not": {"required": ["scenes"]}} if "scenes" in properties else {}
    for tool in plots:
        branch = {"properties": {"op": {"enum": [tool.name]}}}
        if tool.name == "propose_plot_patch":
            branch.update(no_scenes)
        for key in ("oneOf", "required"):
            if key in tool.parameters:
                branch[key] = tool.parameters[key]
        branches.append(branch)
    if others := [t.name for t in tools if t not in plots]:
        # The two plot operations use the same snapshot schema. Encode it only
        # once, and only when another operation widened the shared content field.
        snapshot = _field(plots[0].parameters["properties"]["content"])
        if snapshot != properties["content"]:
            branches = [{"properties": {"content": snapshot}, "anyOf": branches}]
        branches.append({"properties": {"op": {"enum": others}}, **no_scenes})
    return branches


def _declaration(name: str, tools: list[ToolDeclaration], *, workflow: bool) -> ToolDeclaration:
    choices = [t.name for t in tools]
    # Keep older context declarations byte-identical on resume. The extended
    # family lists mandatory fields only; all optional bounds stay in schema.
    required_only = "suggest_creation_step" in choices or (
        workflow and name in {"yx_story_read", "yx_materials_read", "yx_plot_read"}
    )
    fields: dict[str, list[dict[str, Any]]] = {}
    common_required = set(tools[0].parameters.get("required", ()))
    signatures = []
    for t in tools:
        required = set(t.parameters.get("required", ()))
        common_required.intersection_update(required)
        keys = []
        for key, schema in t.parameters["properties"].items():
            choices_for_field = fields.setdefault(key, [])
            candidate = _field(schema)
            if candidate not in choices_for_field:
                choices_for_field.append(candidate)
            if key in required or not required_only:
                keys.append(key if key in required else key + "?")
        signatures.append(f"{t.name}({','.join(keys)})")
        if t.name == "stage_plot_graph":
            signatures.append(t.description)
    properties = {key: _union(options) for key, options in fields.items()}
    parameters = {
        "type": "object", "additionalProperties": False, "required": ["op", *sorted(common_required)],
        "properties": {"op": {"type": "string", "enum": choices}, **properties},
    }
    if name == "yx_chapter_stage" and (branches := _plot_branches(tools, properties)):
        parameters["anyOf"] = branches
    if name == "yx_materials_write":
        # Group branches with the same required fields. A label-only position
        # must not make action optional for an entity edit in the same batch.
        by_required: dict[tuple[str, ...], list[str]] = {}
        for tool in tools:
            keys = tuple(sorted(set(tool.parameters.get("required", ())) - common_required))
            by_required.setdefault(keys, []).append(tool.name)
        if len(by_required) > 1:
            parameters["anyOf"] = [
                {"properties": {"op": {"enum": ops}}, "required": list(keys)}
                for keys, ops in by_required.items()
            ]
    return ToolDeclaration(
        name=name,
        description=("op(required fields). " if required_only else "op(fields), ? optional. ") + " ".join(signatures),
        parameters=parameters,
    )


def project_tools(declarations: Sequence[ToolDeclaration]) -> ToolProjection:
    """Preserve first occurrence order and restrict each enum to this batch."""
    original = tuple(declarations)
    names = {item.name for item in original}
    if "request_tool_capabilities" not in names:
        return ToolProjection(original, {})
    workflow = "creative_workflow" in names
    groups: dict[str, list[ToolDeclaration]] = {}
    for item in original:
        family = _family(item.name, workflow)
        if (family and family not in names and "properties" in item.parameters
                and "op" not in item.parameters["properties"] and "$defs" not in item.parameters):
            groups.setdefault(family, []).append(item)
        else:
            groups[item.name] = [item]
    projected = []
    passthrough = set()
    members = {}
    for name, group in groups.items():
        if name == group[0].name:
            tool = group[0]
            passthrough.add(name)
            if name in _STANDALONE:
                tool = replace(tool, parameters=_field(tool.parameters))
            projected.append(tool)
        else:
            projected.append(_declaration(name, group, workflow=workflow))
            members[name] = tuple(item.name for item in group)
    return ToolProjection(tuple(projected), members, frozenset(passthrough))
