"""C4 的原文落点：`AgentStore` 上的 `ArtifactStore` 适配器（作者 2026-10-17 决定：B 新表）。

三条自我约束，都对得上包的协议（`yanxu_harness/context/artifacts.py#ArtifactStore`）：

* **按项目/会话构造**：`put/get/holds` 都只碰 `(project_id, session_id)` 那一格，跨项目读不到不是靠
  额外判断，而是"这台 store 里根本没有那个 id"这个结构事实；
* **durability 如实回答 `DURABLE`**：落的是同一个 `agent.sqlite3`（随项目备份、随项目删除），
  所以包允许 `require_durable=True` 的引用；
* **不自己造截断逻辑**：视图文本与 `omitted_chars` 全部来自包的 `bounded_tool_output`，
  适配器只负责把字节送进那张表、把字节取回来。

失败一律抛 `AgentConflict`/`KeyError`（宿主既有词汇），由调用方决定是"这次工具结果退回
`payload_too_large`"还是"报告一个读不到"。**不静默**：存不进去就不发引用。
"""

from __future__ import annotations

from typing import Any, Mapping

from yanxu_harness.context.artifacts import ArtifactRef
from yanxu_harness.errors import ContractError
from yanxu_harness.storage.ports import Durability

from ..agent_store import AgentStore


class AgentToolOutputStore:
    """把 `agent_v2_tool_outputs` 包成包的 `ArtifactStore`（一个会话一台）。

    RB02：构造时可选带上**孩子身份**（child run / attempt / call / 工具名 / 范围指纹）。带上时，
    `put` 与 `get/holds` 都按这一个孩子的签发记录走：同一个 session 里的父/兄弟引用读不到，
    范围指纹变了的旧引用也读不到。不带时就是父会话自己的那一格。
    """

    def __init__(
        self,
        journal: AgentStore,
        *,
        session_id: str,
        turn_id: str = "",
        child: Mapping[str, Any] | None = None,
    ) -> None:
        self._journal = journal
        self._session_id = str(session_id)
        self._turn_id = str(turn_id or "")
        self._child = dict(child or {})

    @property
    def child_run_id(self) -> str:
        return str(self._child.get("child_run_id") or "")

    @property
    def scope_fingerprint(self) -> str:
        return str(self._child.get("scope_fingerprint") or "")

    # --- 包的协议 -------------------------------------------------------

    def put(
        self,
        content: bytes,
        *,
        media_type: str = "text/plain",
        source_call_id: str = "",
        source_tool_name: str = "",
    ) -> ArtifactRef:
        stored = self._journal.put_tool_output(
            session_id=self._session_id,
            content=content,
            media_type=media_type,
            source_call_id=source_call_id,
            source_tool_name=source_tool_name,
            turn_id=self._turn_id,
            child={
                **self._child,
                "call_id": str(self._child.get("call_id") or source_call_id or ""),
                "tool_name": str(self._child.get("tool_name") or source_tool_name or ""),
            }
            if self._child
            else None,
        )
        return ArtifactRef(**stored)

    def get(self, artifact_id: str) -> bytes | None:
        return self._journal.get_tool_output(
            self._session_id,
            artifact_id,
            child_run_id=self.child_run_id,
            scope_fingerprint=self.scope_fingerprint,
        )

    def holds(self, artifact_id: str) -> bool:
        return self._journal.holds_tool_output(
            self._session_id,
            artifact_id,
            child_run_id=self.child_run_id,
            scope_fingerprint=self.scope_fingerprint,
        )

    @property
    def durability(self) -> Durability:
        return Durability.DURABLE

    # --- 宿主的补充面（不是包的协议，插桩与报告用）------------------------

    def describe(self) -> dict[str, Any]:
        return {
            "project_id": self._journal.project_id,
            "session_id": self._session_id,
            "turn_id": self._turn_id,
            "child_run_id": self.child_run_id,
            "durability": self.durability.value,
        }


def bounded_view_for(
    store: AgentToolOutputStore,
    content: str,
    *,
    call_id: str,
    tool_name: str,
    head_chars: int,
    tail_chars: int,
    max_chars: int,
) -> Any:
    """按作者定的保留量把超限结果换成包的视图（原文先落库，再生成视图）。

    三条硬规矩由包自己执行、这里不重复：只对**超过** `max_chars` 的内容生效；`require_durable`
    不满足就拒绝；先 `put` 再 `holds` 校验。`ContractError` 原样上抛 —— 调用方据此把这次结果
    退回宿主原来的 `payload_too_large`（**不发一个读不回来的引用**）。
    """

    from yanxu_harness.context.artifacts import ToolOutputPolicy, bounded_tool_output

    policy = ToolOutputPolicy(
        max_chars=int(max_chars),
        head_chars=int(head_chars),
        tail_chars=int(tail_chars),
        require_durable=True,
    )
    view = bounded_tool_output(
        content, policy=policy, store=store, call_id=str(call_id), tool_name=str(tool_name)
    )
    if not store.holds(view.ref.artifact_id):
        raise ContractError(
            f"the artifact store returned a reference it does not hold: {view.ref.artifact_id}"
        )
    return view


#: 作者 2026-10-17 定的保留量（C4）：头部 16,000 + 尾部 1,500，超过 18,000 才定形。
#: 这组数是**量过**的：视图文本 18,047 字符、加宿主结果外壳 18,449，仍在默认上限 20,000 之内
#: （18,000/1,500 那一组是 20,047 / 20,450，会越过上限、把最后那行 `artifact_ref` 砍掉）。
TOOL_OUTPUT_HEAD_CHARS = 16_000
TOOL_OUTPUT_TAIL_CHARS = 1_500
TOOL_OUTPUT_MAX_CHARS = 18_000

#: 视图外壳（横幅 + 段标注 + 引用行 + JSON 结果外层）的实测开销，留一点余量。
_VIEW_OVERHEAD_CHARS = 600


def scaled_tool_output_limits(context_window: int | None = None) -> tuple[int, int, int]:
    """按模型窗口动态放大工具输出卸载阈值与保留量；未知或 <=64K 保持作者选定的 C4 默认值。"""

    if not isinstance(context_window, int) or isinstance(context_window, bool) or context_window <= 64_000:
        return (TOOL_OUTPUT_HEAD_CHARS, TOOL_OUTPUT_TAIL_CHARS, TOOL_OUTPUT_MAX_CHARS)
    factor = min(4.0, max(1.0, context_window / 64_000))
    return (
        int(TOOL_OUTPUT_HEAD_CHARS * factor),
        int(TOOL_OUTPUT_TAIL_CHARS * factor),
        int(TOOL_OUTPUT_MAX_CHARS * factor),
    )


def bounded_view_for_result(
    content: str,
    *,
    journal: Any,
    session_id: str,
    turn_id: str,
    call_id: str,
    tool_name: str,
    result_cap: int,
    child: Mapping[str, Any] | None = None,
    context_window: int | None = None,
) -> Any:
    """按这个工具**自己的**上限与模型窗口缩放保留量，再生成包的视图；放不下就抛 `ContractError`。

    为什么要缩放：宿主的 `max_result_chars` 因工具而异（默认 20,000，待审提案 2,400，
    上下文/规则文档 80,000）。固定用 18,000 去截一个上限 2,400 的工具，视图本身就会越过那道
    闸门 —— 而被砍掉的是**最后一行引用**，等于原文静默丢失；而在大窗模型 + 大上限工具上，
    按窗口放大保留量可避免不必要的激进截断。所以按比例缩，并且**生成后再量一次**。
    """

    store = AgentToolOutputStore(
        journal,
        session_id=session_id,
        turn_id=turn_id,
        child={
            **(dict(child) if child else {}),
            "call_id": call_id,
            "tool_name": tool_name,
        }
        if child
        else None,
    )
    cap = int(result_cap)
    allowance = cap - _VIEW_OVERHEAD_CHARS
    if allowance < 1_000:
        raise ContractError(
            f"{tool_name}: 这个工具的结果上限只有 {cap} 字符，放不下\"头 + 尾 + 引用\"，"
            "保持宿主原来的截断"
        )
    base_head, base_tail, base_max = scaled_tool_output_limits(context_window)
    scale = min(1.0, allowance / (base_max + _VIEW_OVERHEAD_CHARS))
    head = max(1, int(base_head * scale))
    tail = max(0, int(base_tail * scale))
    max_chars = head + tail + 400
    if len(content) <= max_chars:
        raise ContractError(
            f"{tool_name}: 缩放后的阈值 {max_chars} 不小于这条结果（{len(content)} 字符），不构成截断"
        )
    view = bounded_view_for(
        store,
        content,
        call_id=call_id,
        tool_name=tool_name,
        head_chars=head,
        tail_chars=tail,
        max_chars=max_chars,
    )
    return view
