"""0.6.0 P02：宿主结果与 checkpoint 协议（只定义，不接库）。

计划 §5.1 明确 `suspended` 是 StoryIDE 对上游的**扩展**，不是上游现成 API：上游低层
before hook 的 `block` 只产出一条错误工具结果，而 StoryIDE 的待审批是**持久状态**，
要能重启、能被重复批准且幂等。所以这张表放在 `agent_runtime`（宿主侧），core 只通过
协议看见它，不知道 SQLite、operation journal 或 lease。

同一理由适用于 `outcome_unknown`：它是一等终态，只能被**证据**改写，不能被 hook 或模型
文字改成成功（计划 §5.2 末段与 AGENTS.md 的显式状态要求）。`with_terminal()` 把这条
写成一个会拒绝的方法，而不是注释。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

__all__ = [
    "CHECKPOINT_SCHEMA_VERSION",
    "ENGINE_ID",
    "HOST_TERMINAL_STATUSES",
    "HostOutcome",
    "PendingInteraction",
    "RunCheckpoint",
    "SecretReference",
    "is_terminal",
]

ENGINE_ID = "storyide-agent-core"
CHECKPOINT_SCHEMA_VERSION = 2

# 五个宿主终态。名字固定，SSE 与 UI 都按它投影。
HOST_TERMINAL_STATUSES = ("completed", "suspended", "failed", "canceled", "outcome_unknown")
# 只有这些可以被后续事件写回；`outcome_unknown` 与 `suspended` 不在其中。
_UPGRADABLE_FROM = frozenset()
# 允许的正常迁移：running → 任一终态；suspended → completed/failed/canceled/outcome_unknown。
_ALLOWED: dict[str, frozenset[str]] = {
    "suspended": frozenset({"completed", "failed", "canceled", "outcome_unknown"}),
    "outcome_unknown": _UPGRADABLE_FROM,
    "completed": _UPGRADABLE_FROM,
    "failed": _UPGRADABLE_FROM,
    "canceled": _UPGRADABLE_FROM,
}


def is_terminal(status: str) -> bool:
    return status in HOST_TERMINAL_STATUSES


@dataclass(frozen=True)
class SecretReference:
    """凭据只存引用。原始 key 不得进 checkpoint / 备份 / 事件（计划 §5.3、AGENTS.md）。"""

    source: str
    version: str = ""

    def reveal_placeholder(self) -> str:
        return f"<secret:{self.source}>"


@dataclass(frozen=True)
class PendingInteraction:
    """一条待批准/待回答的挂起项。`args_hash` 与 `target_version` 是批准参数冻结的依据。"""

    interaction_id: str
    tool_call_id: str
    tool_name: str
    args_hash: str
    target_version: str | None = None
    expires_at: float | None = None
    decided: bool = False


@dataclass(frozen=True)
class HostOutcome:
    """一次宿主执行的终态。`run_id` 是迟到回调做 fencing 的键。"""

    status: str
    run_id: str
    detail: str = ""
    # 结果未知时，宿主必须给出「有没有可能已经落盘」的证据，不能靠猜。
    side_effect_evidence: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in HOST_TERMINAL_STATUSES:
            raise ValueError(
                f"未知宿主终态 {self.status!r}，只允许 {HOST_TERMINAL_STATUSES}；"
                "把 provider 失败、超时、取消压成一个状态会丢可恢复性"
            )
        if self.status == "outcome_unknown" and not self.side_effect_evidence:
            raise ValueError("outcome_unknown 必须带副作用证据，否则无法判定能否重领")

    def with_terminal(self, next_status: str) -> "HostOutcome":
        """唯一允许的迁移入口：`outcome_unknown` 不接受被改写为成功。"""
        allowed = _ALLOWED.get(self.status, _UPGRADABLE_FROM)
        if next_status not in allowed:
            raise ValueError(
                f"{self.status} → {next_status} 不是合法迁移"
                + ("；outcome_unknown 只能由新证据开启新 run，不能被改写成成功" if self.status == "outcome_unknown" else "")
            )
        return HostOutcome(
            status=next_status,
            run_id=self.run_id,
            detail=self.detail,
            # 证据必须跟着走：迁到 outcome_unknown 时若丢掉它，就等于绕过了必填检查。
            side_effect_evidence=self.side_effect_evidence,
        )


@dataclass(frozen=True)
class RunCheckpoint:
    """版本化 checkpoint：够让 P08 的恢复不重跑已执行工具、够让 P09 判断可迁移性。"""

    schema_version: int
    engine_id: str
    run_id: str
    outcome: HostOutcome
    messages: tuple[Any, ...] = ()
    # 暂停那一批 tool call 的完整声明（plain JSON 形状）。没有它就分不清「未执行」和
    # 「压根没这批调用」，恢复只能猜（计划 §5.1 第 1 条）。
    tool_calls: tuple[Mapping[str, Any], ...] = ()
    # 已完成与未执行的 tool call 必须分开存，否则恢复时只能猜（计划 §5.1 第 1 条）。
    executed_tool_call_ids: tuple[str, ...] = ()
    pending_interactions: tuple[PendingInteraction, ...] = ()
    unexecuted_tool_call_ids: tuple[str, ...] = ()
    config_fingerprint: str = ""
    tools_fingerprint: str = ""
    instructions_fingerprint: str = ""
    # New core runs bind resume to the exact model-visible subset. Missing means a
    # legacy/full-set checkpoint and keeps the pre-routing compatibility path.
    exposure_manifest: Mapping[str, Any] | None = None
    policy_fingerprint: str = ""
    secret: SecretReference | None = None
    #: 这次运行的**绝对**期限（epoch 秒，None = 没有期限）。跨进程恢复必须沿用它：
    #: 重启/批准之后重新起算一份完整期限，等于把「跑不完就停」悄悄变成「可以一直跑」。
    deadline_at: float | None = None

    def __post_init__(self) -> None:
        if self.schema_version < 1:
            raise ValueError("schema_version 必须显式给出且 >= 1；缺版本号的 checkpoint 不可迁移")
        if self.engine_id != ENGINE_ID:
            raise ValueError(f"engine_id 必须是 {ENGINE_ID!r}，混合引擎的 checkpoint 不能互相恢复")
        if not isinstance(self.outcome, HostOutcome):
            raise TypeError("checkpoint 必须带宿主终态，不能裸存消息")
        if self.secret is not None and not isinstance(self.secret, SecretReference):
            raise TypeError("凭据只能以 SecretReference 形式进 checkpoint")
        if self.exposure_manifest is not None and not isinstance(self.exposure_manifest, Mapping):
            raise TypeError("exposure_manifest must be a neutral mapping")
        if self.deadline_at is not None and (
            not isinstance(self.deadline_at, (int, float)) or isinstance(self.deadline_at, bool)
        ):
            raise TypeError("checkpoint 的 deadline_at 只能是 epoch 秒或 None")

    @property
    def resumable(self) -> bool:
        """只有挂起且未执行队列可判定，才允许同 run 恢复。"""
        return self.outcome.status == "suspended" and bool(self.pending_interactions)

    def without_secrets(self) -> Sequence[str]:
        return () if self.secret is None else (self.secret.reveal_placeholder(),)
