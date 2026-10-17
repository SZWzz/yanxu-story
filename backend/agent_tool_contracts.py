"""Stable tool-call contracts shared by the Agent host and tool adapters.

This module owns dependency/context data, tool metadata types, and the shared
write-operation idempotency key. Runtime authorization and journaling stay in
the compatibility gateway; categorized handlers and the tool catalog have
dedicated adapter and registry modules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Mapping

from pydantic import BaseModel

from .story_state import StoryStateStore


# ``author_action`` is authorized by the current turn's explicit author intent;
# its handler must validate the trusted exposure manifest before writing.
ToolAccess = Literal["read", "propose", "mutate", "author_action"]
ToolHandler = Callable[["AgentToolContext", BaseModel], Any | Awaitable[Any]]
ToolPreview = Callable[["AgentToolContext", BaseModel], Mapping[str, Any]]


@dataclass(frozen=True)
class AgentToolContext:
    """Server-owned dependencies available to one model tool call."""

    project_id: str
    session_id: str
    turn_id: str
    run_id: str
    attempt_id: str
    store: StoryStateStore
    notes_root: Path
    workspace_root: Path | None = None
    context_snapshot: Mapping[str, Any] = field(default_factory=dict)
    tool_call_id: str | None = None
    is_cancelled: Callable[[], bool] | None = None
    worker_id: str | None = None
    lease_token: str | None = None
    lease_is_valid: Callable[[], bool] | None = None
    approved_interactions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # 作者已经拒绝过的那几笔：Python core 侧「等作者」由这座网关说出口，
    # 所以「没批过」与「批过又被拒」必须分得开 —— 把拒绝当成没问过，
    # 等于让作者每按一次「拒绝」就再收到一次同样的审批提示。
    declined_interactions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    operation_journal: Any | None = None
    available_tool_names: frozenset[str] | None = None
    authorization_mode: str = "auto"
    # ToolLoopGuard stays an opaque host dependency to avoid importing the
    # handler module back into this shared contract module.
    loop_guard: Any | None = None
    operation_id: str | None = None
    # Frozen server-side target/source versions from the approved preview.
    # Model arguments may repeat these values but never establish them.
    approval_baseline: Mapping[str, Any] = field(default_factory=dict)
    # PydanticAI has a deferred-tool channel; Python core callers set this
    # explicitly so missing approval stays a pending state, not a retry.
    defer_unapproved: bool = False
    # Non-secret, server-selected inference identity for this run. Credentials
    # stay inside the provider adapter and are never part of tool context.
    model_provider: str = ""
    model_id: str = ""
    agent_store: Any | None = None
    # HA05 S3：只在**父任务**的上下文里存在。子任务的上下文里它是 None —— 这就是「只允许一层」
    # 的执行面落点（孩子拿不到委派器，也就发不出第二次委派）。
    child_delegator: Any | None = None
    #: 发起这次调用的**模型动作批次**（core 的 batch reference）。包的 `accepts_batch_reference`
    #: 会按签名把它交给 `execute`；委派身份（`derive_spawn_identity(parent, model_action, call_id)`）
    #: 要它，否则「同一段文字出现在另一个动作里」就分不开了。没有批次的调用者为空串。
    model_action_id: str = ""


@dataclass(frozen=True)
class ToolDefinition:
    """One model-visible tool and its StoryIDE adapter."""

    name: str
    description: str
    args_model: type[BaseModel]
    category: str
    access: ToolAccess
    handler: ToolHandler
    requires_approval: bool = False
    model_visible: bool = True
    # Compatibility adapters stay registered so persisted calls can be read
    # and migrated, but the current Agent contract must identify them without
    # relying on names or descriptions.
    legacy: bool = False
    sequential: bool = False
    max_result_chars: int = 20_000
    risk_level: Literal["low", "medium", "high"] = "low"
    preview: ToolPreview | None = None
    # Direct writes may commit after tool approval. Candidate-staging tools
    # must leave this false so approval never silently adopts into canon.
    auto_commit_on_approval: bool = False
    # Actual handler effects are catalog metadata, distinct from the approval
    # mode and the route phase that exposed this tool.
    side_effects: tuple[str, ...] = ()


def _agent_idempotency_key(ctx: AgentToolContext, suffix: str) -> str:
    """Build the stable idempotency key shared by Agent tool write adapters."""

    return f"agent:{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or suffix}"
