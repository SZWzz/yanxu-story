"""The single server-owned Yanxu tool definition catalogue."""

from __future__ import annotations

from collections.abc import Mapping

from .agent_tool_catalog_collaboration import collaboration_tools
from .agent_tool_catalog_plot import plot_tools
from .agent_tool_catalog_story import MAX_STORY_RULES_TOOL_RESULT_CHARS, story_tools
from .agent_tool_catalog_workspace import MAX_CONTEXT_TOOL_RESULT_CHARS, workspace_tools
from .agent_tool_catalog_writing import writing_tools
from .agent_tool_contracts import ToolDefinition, ToolHandler

__all__ = ["MAX_CONTEXT_TOOL_RESULT_CHARS", "MAX_STORY_RULES_TOOL_RESULT_CHARS", "build_story_tool_catalog"]


def build_story_tool_catalog(handlers: Mapping[str, ToolHandler]) -> tuple[ToolDefinition, ...]:
    """Keep registration order stable for declaration fingerprints and paused sessions."""
    return (
        *workspace_tools(handlers),
        *story_tools(handlers),
        *writing_tools(handlers),
        *collaboration_tools(handlers),
        *plot_tools(handlers),
    )
