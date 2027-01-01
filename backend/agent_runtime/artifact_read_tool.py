"""C4 读取侧：把包的 `artifact.read` 装成宿主的一张模型可见工具。

C4 的另一半（投影侧）已经在包里：`bounded_tool_output` 把超限结果换成
「头 + 尾 + 少掉多少 + `artifact_ref=sha256:…`」的视图，视图最后一句让模型去
**"the artifact read tool"** 取回原文。包连那个工具也一起给了
（`yanxu_harness/tools/artifact_read.py`：READ 效果、只认 `sha256:` 引用、分步切片并说明
返回了哪一段）。宿主这边缺的**只有形状**：宿主注册表要一张 pydantic args 模型 +
`category`/`access`/`handler`，而包的 handler 收 mapping、抛 `ContractError`。

这个模块就是那层薄适配，三条自我约束：

* **不重新实现读取**：切片、边界提示、细节字段都来自包的 handler；这里只把参数与结果搬过边界；
* **不放宽引用校验**：`artifact_ref` 必须是内容 id（pydantic 先挡路径/URL，包的
  `read_artifact` 再挡一次），模型没法把台词里出现的路径变成一次读取；
* **不自己注册**：原文落点（见 `docs/implementation/standalone-harness-adoption-c4-decision.md`）
  没拍定之前**不进生产目录** —— 没有 store 就没有引用，给模型一个永远读不到的工具
  等于伪造一次成功。

`ContractError` 在这里一律翻成 `ToolArgsInvalid`（"改好了再来"）而不是 `ToolRejected`：这个
handler 能撞到的契约错误是**闭合的一小撮** —— 参数格式（已被 pydantic 挡掉）、offset 越界、
引用在本 store 里不存在 —— 全是模型自己的输入错，没有一条是宿主缺陷。翻成模型看得见的错误结果，
既不让整回合炸掉，也不假装读到了东西。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from yanxu_harness.context.artifacts import ArtifactStore
from yanxu_harness.errors import ContractError
from yanxu_harness.tools.artifact_read import (
    ARTIFACT_READ_TOOL,
    DEFAULT_MAX_CHARS,
    artifact_read_definition,
)

from ..agent_tool_contracts import AgentToolContext, ToolDefinition
from ..agent_tool_outcomes import ToolArgsInvalid

#: 与包的视图文本指向的同一个名字（`ARTIFACT_READ_TOOL = "artifact.read"`）。
#: 换成别的名字，模型就得靠猜 —— 视图那句只说 "the artifact read tool"。
ARTIFACT_READ_TOOL_NAME = ARTIFACT_READ_TOOL

#: 目录分类：只读上下文面。宿主若干地方按 `access` / `category` 决定要不要批审，
#: 这个工具是 READ，所以照旧走"只读不需要批准"。
ARTIFACT_READ_CATEGORY = "context.artifact"

#: 宿主在**每一次工具调用**上还有一道自己的结果上限（`ToolDefinition.max_result_chars`，
#: 见 `backend/agent_tools.py` 的执行路径）。它比包那一层**更早**生效，所以读取窗口必须
#: 连同横幅/段标注/`next offset` 行一起留在上限之内 —— 否则引用会被那道老闸门砍掉，
#: 等于原文丢了而且是静默丢。这里给窗口外加一段余量。
ARTIFACT_READ_RESULT_HEADROOM = 4_000

#: 生产会话 `artifact.read` 的单次读取窗口（138 KB 规则包约 3–4 次翻页即可读完）。
#: `artifact_read_tool(..., max_chars=DEFAULT_MAX_CHARS)` 的显式默认保持 20_000 以兼容既有契约测试。
SESSION_ARTIFACT_READ_MAX_CHARS = 40_000


class ArtifactReadArgs(BaseModel):
    """`artifact.read` 的两个参数（形状与包的 validator 一致）。"""

    artifact_ref: str = Field(
        # 只在这里挡「不是内容 id 的东西」（路径、URL、随便一个字符串）。摘要长度留给包的
        # `read_artifact` 判 —— 宿主不该发明一条比契约更严的格式规则。
        pattern=r"^sha256:[0-9a-fA-F]{16,128}$",
        description=(
            "The artifact_ref from a bounded tool result view (a content id like 'sha256:…'). "
            "A file path, URL or other handle is not an artifact reference."
        ),
    )
    offset: int = Field(
        default=0,
        ge=0,
        description="Character offset to start from when the original is larger than one read.",
    )


def artifact_read_tool(
    store: ArtifactStore,
    *,
    name: str = ARTIFACT_READ_TOOL_NAME,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> ToolDefinition:
    """宿主侧的 `artifact.read`：包的实现 + 宿主的定义形状。

    `store` 必须是**按项目/会话构造**的那一个：跨项目读不到不是靠额外判断，而是靠
    「这台 store 里根本没有那个 id」这个结构事实。
    """

    package_definition = artifact_read_definition(store, name=name, max_chars=max_chars)

    def handler(_context: AgentToolContext, arguments: ArtifactReadArgs) -> Any:
        try:
            return package_definition.handler(_context, arguments.model_dump(exclude_none=True))
        except ContractError as refusal:
            raise ToolArgsInvalid(str(refusal)) from refusal

    return ToolDefinition(
        name=name,
        description=package_definition.description,
        args_model=ArtifactReadArgs,
        category=ARTIFACT_READ_CATEGORY,
        access="read",
        handler=handler,
        max_result_chars=int(max_chars) + ARTIFACT_READ_RESULT_HEADROOM,
    )


def _store_for(context: Any) -> Any:
    """按调用时的会话与**读主体**现造 store。

    RB02：孩子那一跑带上自己的 child run 事实 —— 于是「跨项目/跨会话的引用读不到」之外，
    「同一个 session 里父/兄弟的引用」也读不到（那不是结构化隔离能盖住的，是同 session 共存的
    真实情形）。父任务不带这个事实，按会话自己的签发记录读。
    """

    journal = getattr(context, "operation_journal", None)
    session_id = str(getattr(context, "session_id", "") or "")
    if journal is None or not session_id:
        raise ToolArgsInvalid("this run has no artifact store; the reference cannot be read")
    from .tool_output_store import AgentToolOutputStore
    from ..agent_child_scope import child_artifact_scope

    return AgentToolOutputStore(
        journal,
        session_id=session_id,
        turn_id=str(getattr(context, "turn_id", "") or ""),
        child=child_artifact_scope(context),
    )


def _session_artifact_read_handler(context: AgentToolContext, arguments: ArtifactReadArgs) -> Any:
    """模块级 handler —— 目录每次重建时拿到的仍是**同一个**函数对象（声明比较靠这一点）。"""

    if context.context_snapshot.get("_book_settings") or context.context_snapshot.get("book_selection"):
        local = getattr(context.operation_journal, "tool_output_from_turn", None)
        if not local or not local(context.session_id, context.turn_id, arguments.artifact_ref):
            raise ToolArgsInvalid("请重新读取本轮所选的设定，无法使用其他回合的结果。")
    return artifact_read_tool(
        _store_for(context),
        name=ARTIFACT_READ_TOOL_NAME,
        max_chars=SESSION_ARTIFACT_READ_MAX_CHARS,
    ).handler(context, arguments)


def session_artifact_read_tool() -> ToolDefinition:
    """生产目录里的 `artifact.read`：store **由调用时那次工具调用的会话**决定。

    为什么不像别处那样把 store 绑死：原文按 `(project_id, session_id)` 隔离（见
    `backend/agent_runtime/tool_output_store.py`），而注册表是**进程级**的一份。所以这里在 handler
    里按 `AgentToolContext` 现造那台会话的 store。

    没有账本（例如离线脚本里的裸 context）时同样现造失败 → 翻成 `ToolArgsInvalid`：宁可模型收到
    "这个引用读不到"，也不要让它拿到一台能跨会话读的 store。
    """

    return ToolDefinition(
        name=ARTIFACT_READ_TOOL_NAME,
        description=(
            "Read back the original content of a tool result that was shown to you in bounded form. "
            "Pass the artifact_ref from that view (a content id like 'sha256:…'; a path or URL is "
            "not an artifact reference). Returns at most one window and says which range it returned, "
            "so a large original can be walked in bounded steps."
        ),
        args_model=ArtifactReadArgs,
        category=ARTIFACT_READ_CATEGORY,
        access="read",
        handler=_session_artifact_read_handler,
        max_result_chars=SESSION_ARTIFACT_READ_MAX_CHARS + ARTIFACT_READ_RESULT_HEADROOM,
    )
