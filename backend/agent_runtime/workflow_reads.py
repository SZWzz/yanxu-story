"""Reduce repeated read payloads only in the provider view of one creative turn."""
from __future__ import annotations

from dataclasses import replace
import json
from typing import Any

from ..agent_core.types import AssistantMessage, TextContent, ToolCall, ToolResultMessage


def _compact_contract(body: ToolResultMessage, plan: ToolResultMessage) -> ToolResultMessage:
    """Keep the full read_blueprint target and reference it from the same batch's chapter."""
    try:
        data = json.loads(body.content[0].text)
        source = json.loads(plan.content[0].text)
        chapter = data["chapter"]
        contract = chapter["contract"]
        blueprint = contract["blueprint"]
        revision = blueprint["adopted_revision_id"]
        if (not isinstance(revision, str) or not revision or source["adopted_revision_id"] != revision
                or source["alignment"] != "adopted" or "goals" in blueprint or "reference" in blueprint
                or not chapter["id"] or source["scope_key"] != f"chapter:{chapter['id']}"
                or data.get("withheld") or source.get("withheld")):
            return body
        fields = {k: v for k, v in blueprint.items() if k not in {"schema_version", "adopted_revision_id"}}
        if "goals" in contract:
            fields["goals"] = contract["goals"]
        # Compare serialized JSON as well as the revision. A partial result,
        # local edit or a missing key must never stand in for the original.
        other = {k: source["content"][k] for k in fields}
        if json.dumps(fields, sort_keys=True) != json.dumps(other, sort_keys=True):
            return body
        contract.pop("goals", None)
        for key in fields:
            blueprint.pop(key, None)
        blueprint["reference"] = f"章纲与目标同本批 read_blueprint 调用 {plan.tool_call_id}"
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, KeyError, ValueError, AttributeError, RecursionError):
        return body
    if len(text) >= len(body.content[0].text):
        return body
    return replace(body, content=[TextContent(text=text)])


_WORKFLOW_READS = frozenset({
    "creative_workflow", "view_skill", "read_blueprint", "read_chapter", "read_plot_graph",
    "read_plot_node", "get_current_context", "search_story_context",
})


def fold_repeated_reads(messages: list[Any]) -> list[Any]:
    """All reads have already run. Omit identical text only if its source remains in this view."""
    calls: dict[str, ToolCall] = {}
    seen: dict[tuple[str, str], ToolResultMessage] = {}
    pair: dict[str, int] = {}
    view = messages
    for i, message in enumerate(messages):
        if isinstance(message, AssistantMessage):
            pair.clear()
            calls = {b.id: b for b in message.content if isinstance(b, ToolCall) and b.name in _WORKFLOW_READS}
        if not isinstance(message, ToolResultMessage):
            continue
        call = calls.get(message.tool_call_id)
        if not call or call.name != message.tool_name:
            continue
        key = call.name, json.dumps(call.arguments, sort_keys=True, ensure_ascii=False)
        if (message.is_error or len(message.content) != 1 or not isinstance(message.content[0], TextContent)
                or len(message.content[0].text) < 256):
            seen.pop(key, None)
            continue
        previous = seen.get(key)
        if not previous or previous.content != message.content:
            seen[key] = message
            if call.name in {"read_chapter", "read_blueprint"}:
                pair[call.name] = i
                if len(pair) == 2:
                    index = pair["read_chapter"]
                    compact = _compact_contract(messages[index], messages[pair["read_blueprint"]])
                    if compact is not messages[index]:
                        if view is messages:
                            view = list(messages)
                        view[index] = compact
                    pair.clear()
            continue
        if view is messages:
            view = list(messages)
        note = f"已重新核对，结果与本轮 {call.name} 调用 {previous.tool_call_id} 完全相同，沿用该结果。"
        view[i] = replace(message, content=[TextContent(text=note)])
    return view
