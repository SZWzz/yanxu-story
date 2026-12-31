"""Shared run failures, checkpoint bindings and mutable stream state."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .agent_harness import HarnessEvent
from .agent_store import AgentConflict

_CHECKPOINT_FIELDS = frozenset(
    {
        "agent_compressed_context_version",
        "agent_compressed_context_summary",
        "agent_compressed_context_receipts",
    }
)


class AgentEngineBlocked(RuntimeError):
    """判据说「这会话现在谁都不能跑」。它是显式终态，不是「换个引擎试试」的邀请。"""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class AgentContextPreviewConflict(AgentConflict):
    """The context shown to the author no longer matches the current sources."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _required_context_budget_gaps(bundle: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [
        gap
        for gap in bundle.get("coverage_gaps", [])
        if isinstance(gap, Mapping) and str(gap.get("kind") or "").startswith("required_")
    ]


class CoreRunCanceled(RuntimeError):
    """引擎交回「被作者停下」：走取消那一格，不许被空正文的兜底记成模型失败。"""


class CoreRunFailed(RuntimeError):
    """引擎自己报的失败码与原因。终态代码由它决定，不由「没有正文」猜。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code or "agent_failed"
        self.message = message


@dataclass
class _StreamPhaseState:
    """Mutable streaming state shared by the lifted `_run_turn` phases."""

    assistant_text: list[str]
    usage: dict[str, Any]
    result_history: list[Any]
    continuation_checkpoint: dict[str, Any] | None
    completion_payload: dict[str, Any]
    deferred_events: list[HarnessEvent]
    assistant_delta_buffer: list[str]
    assistant_delta_first_emitted: bool
    assistant_delta_flush_task: asyncio.Task[Any] | None
    assistant_delta_flush_error: Exception | None
    thinking_delta_buffer: list[str]
    thinking_delta_flush_task: asyncio.Task[Any] | None
    thinking_delta_flush_error: Exception | None
    heartbeat_task: asyncio.Task[Any] | None
    context_consumption_payload: dict[str, Any]
    context_consumption_recorded: bool
    plot_phase: str = ""
    plot_result: dict[str, Any] | None = None
