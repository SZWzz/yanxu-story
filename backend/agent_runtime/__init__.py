"""`backend.agent_runtime`：StoryIDE 宿主适配层（对照计划 §3 的目录）。

core（`backend.agent_core`）不知道应用；这一层负责把 core 的通用协议接到 StoryIDE 的
Service/Store/审批/文档写入上。已落：`envelope`（宿主终态与 checkpoint 协议，P02）、
`provider`（OpenAI 兼容 `StreamFn` 与能力矩阵，P06）、`tools`（注册表 → `ToolSpec` 投影与
挂起折形）、`extensions`（能力扩展目录，P07）、`checkpoint`（版本化 checkpoint 与重放式恢复）、
`event_projection`（core 事件 → `HarnessEvent` 产品词汇，P08）。`harness`、`history` 随 P09 补；service 接入 core 引擎之前，生产路径仍走 PydanticAI（计划「P09 前不切」）。
"""

from .envelope import (
    HOST_TERMINAL_STATUSES,
    HostOutcome,
    PendingInteraction,
    RunCheckpoint,
    SecretReference,
    is_terminal,
)

__all__ = [
    "HOST_TERMINAL_STATUSES",
    "HostOutcome",
    "PendingInteraction",
    "RunCheckpoint",
    "SecretReference",
    "is_terminal",
]
