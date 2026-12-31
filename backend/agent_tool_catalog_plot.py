"""Chapter plot tool definitions. There is deliberately no model-facing confirm operation."""

from __future__ import annotations

from collections.abc import Mapping

from .agent_tool_contracts import ToolDefinition, ToolHandler
from .agent_tool_plot import preview_plot_confirmation, preview_plot_patch
from .agent_tool_schemas import (
    GetPlotChangesArgs,
    PlotGraphArgs,
    ProposePlotPatchArgs,
    ReadPlotGraphArgs,
    ReadPlotNodeArgs,
    RequestPlotConfirmationArgs,
    StagePlotGraphArgs,
)


def plot_tools(handlers: Mapping[str, ToolHandler]) -> tuple[ToolDefinition, ...]:
    return (
        ToolDefinition(
            name="read_plot_graph",
            description="Read this task's plot graph. Page nodes and edges via next_offset at the same revision.",
            args_model=ReadPlotGraphArgs,
            category="story.plot.read",
            access="read",
            handler=handlers["_read_plot_graph"],
            max_result_chars=220_000,
        ),
        ToolDefinition(
            name="read_plot_node",
            description="Read one plot scene with its connected edges and route memberships.",
            args_model=ReadPlotNodeArgs,
            category="story.plot.read",
            access="read",
            handler=handlers["_read_plot_node"],
            max_result_chars=220_000,
        ),
        ToolDefinition(
            name="get_plot_changes",
            description="Get changes since a saved plot revision and identify locked and author-edited scenes.",
            args_model=GetPlotChangesArgs,
            category="story.plot.read",
            access="read",
            handler=handlers["_get_plot_changes"],
        ),
        ToolDefinition(
            name="validate_plot_graph",
            description="Check the saved scene graph locally for structural issues before submitting it for review.",
            args_model=PlotGraphArgs,
            category="story.plot.read",
            access="read",
            handler=handlers["_validate_plot_graph"],
        ),
        ToolDefinition(
            name="stage_plot_graph",
            description=(
                "追加 1-4 场 scenes。用短句写 action 选择、outcome 后果、reason 前因或呼应。actors 准确姓名，thread 线索标题。"
                "首批 chapter_id，可加 blueprint_draft_id。续批 graph_id,expected_revision。分支改传整图 content，见 story-plot。"
            ),
            args_model=StagePlotGraphArgs,
            category="story.plot.propose",
            access="propose",
            handler=handlers["_stage_plot_graph"],
            sequential=True,
            side_effects=("candidate_write",),
        ),
        ToolDefinition(
            name="propose_plot_patch",
            description="只为作者选中的场景暂存修改建议。reason 用白话说明改了什么、为什么。不得合并或解锁。",
            args_model=ProposePlotPatchArgs,
            category="story.plot.propose",
            access="propose",
            handler=handlers["_propose_plot_patch"],
            sequential=True,
            side_effects=("candidate_write",),
            requires_approval=True,
            preview=preview_plot_patch,
        ),
        ToolDefinition(
            name="request_plot_confirmation",
            description="Finish the saved graph and hand it to the author for review. Does not approve or start prose.",
            args_model=RequestPlotConfirmationArgs,
            category="story.plot.propose",
            access="propose",
            handler=handlers["_request_plot_confirmation"],
            sequential=True,
            side_effects=("candidate_write",),
            requires_approval=True,
            preview=preview_plot_confirmation,
        ),
    )
