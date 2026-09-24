"""`backend.agent_core`：对照 pi-agent-core 0.86.1 的 Python 原生核心。

依赖方向由 `tests/test_agent_core_boundaries.py` 固定：这里不导入 FastAPI、SQLite、
StoryStateStore、AgentStore、PydanticAI、小说模块、厂商 HTTP 客户端或宿主配置。

P02 落了 `types` / `messages` / `events` / `stream` / `cancellation` / `queues`，P03–P04 落
`agent_loop` / `tool_execution`，P05 落 `agent`。宿主侧的 envelope 在 `backend.agent_runtime`。
不宣称与 0.86.1 整包等价 —— 逐项状态见 `docs/implementation/v0.6.0-p01-port-matrix.md`。
"""

from .messages import normalize_context, resolve_transcript
from .stream import EventStream
from .types import (
    AgentContext,
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    ToolCall,
    ToolResultMessage,
    ToolSpec,
    TranscriptContext,
    Usage,
    UserMessage,
)

__all__ = [
    "AgentContext",
    "AssistantMessage",
    "EventStream",
    "Model",
    "StopReason",
    "SystemMessage",
    "ToolCall",
    "ToolResultMessage",
    "ToolSpec",
    "TranscriptContext",
    "Usage",
    "UserMessage",
    "normalize_context",
    "resolve_transcript",
]
