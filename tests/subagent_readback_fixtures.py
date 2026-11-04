"""RB00 的脱敏固定夹具：一份「大到必须按引用读回」的规则资料 + 六个业务工具。

用途（见 `docs/superpowers/plans/2026-10-19-subagent-readback-budget-history-repair-plan.md`
§4 RB00 第 2 项）：把 2026-10-19 那次只读复核的现场变成可重复、可提交、脱敏的输入。

三条自我约束：

* **只写 pytest 的 `tmp_path`**：夹具不打开 `data/.storyide/`，也不读作者正文；
* **确定**：文档内容由固定种子派生，同一份输入每次得到同一串字节（sha256 在用例里现算可对）；
* **不写死产品结论**：关键句只保留公开复核里的**句式口径**（"十三岁入铺"/"熬过五年"/
  "十七岁（入铺第五年）"），不含作者私有正文，也不规定哪一条是正典。

`write_readback_rules` 把三条口径都放进世界里，其中"中部关键句"落在文档中段：它在有界视图
的 head（16,000）与 tail（1,500）之外 —— 所以「读回是不是真的能读到中段」这件事有判别力。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

#: 现场那次 `get_story_rules` 的结果是 88,060 字符（复核文档 §发现的两个工程缺口 1）。夹具的
#: 目标是让同一条工具结果稳定越过它自己的 80,000 字符上限，从而**必然**被换成有界视图。
STORY_RULES_TOOL_LIMIT = 80_000

#: 三条公开的口径（脱敏句式）。
MARK_ENTRY = "十三岁入丹药铺"
MARK_ELAPSED = "熬过五年"
MARK_FIFTH_YEAR = "十七岁（入铺第五年）"

#: 中段关键句：整个字串只出现在文档中部，head/tail 都看不到。
MIDDLE_MARK = f"顾宁{MARK_ENTRY}，{MARK_FIFTH_YEAR}，此前{MARK_ELAPSED}"

#: 世界规则文档里要写多少条 —— 量过：150 条让 `get_story_rules` 的 wire 文本落在 89,198 字符
#: （现场是 88,060），稳定越过它自己的 80,000 上限；中段关键句落在第 21,849 字符处，既不在
#: 有界视图的 head（16,000）里，也不在 tail（1,500）里。
WORLD_RULE_COUNT = 150

#: 复核里孩子拿到的六个业务读工具（`2026-10-19-child-budget-and-age-audit.md`）。
SIX_CHILD_BUSINESS_TOOLS: tuple[str, ...] = (
    "get_story_entity",
    "get_story_rules",
    "list_story_chapters",
    "list_story_entities",
    "list_story_facts",
    "read_blueprint",
)

#: 单孩子请求额度的现行策略上限（`DEFAULT_CHILD_POLICY.budget_units[model_requests]`）。
CHILD_POLICY_REQUEST_CAP = 4

#: 现场那次被申请的额度：3 次。
SITE_BUDGET = 3

#: 包侧写回依赖的内部名（外发别名由 Provider 适配器转换，见 2026-10-19 命名修复）。
ARTIFACT_READ_TOOL = "artifact.read"

#: 读回依赖在计划里的来源理由（机器可读）；不能只写在提示词里。
READBACK_DEPENDENCY_REASON = "bounded-tool-result-readback"


def rule_line(index: int) -> str:
    """第 `index` 条规则：确定、可寻址、彼此不同。"""

    return f"规则{index:03d}：第{index:03d}条世界设定，用于把这条资料撑到必须按引用读回。"


def world_rule_document(*, count: int = WORLD_RULE_COUNT, middle_mark: str = MIDDLE_MARK) -> str:
    """一份 88K 量级的世界规则文档，关键句落在正中间那一条。"""

    middle = count // 2
    lines = ["## 世界规则", ""]
    for index in range(1, count + 1):
        if index == middle:
            lines.append(f"- {middle_mark}")
            continue
        lines.append(f"- {rule_line(index)}")
    return "\n".join(lines) + "\n"


def people_rule_document() -> str:
    """人物规则文档：只留一条与年龄口径相关的脱敏条目。"""

    return "\n".join(
        [
            "## 人物",
            "",
            "### 顾宁",
            "- 类型：人物",
            f"- 简介：{MARK_ENTRY}，{MARK_FIFTH_YEAR}。",
            "- 状态：active",
            "",
        ]
    )


def write_readback_rules(notes_root: str | Path, *, world_count: int = WORLD_RULE_COUNT) -> dict[str, Any]:
    """把规则文档写进 `notes_root`，返回可对账的摘要（路径、字符数、指纹、中段位置）。"""

    root = Path(notes_root)
    root.mkdir(parents=True, exist_ok=True)
    world = world_rule_document(count=world_count)
    people = people_rule_document()
    (root / "世界.md").write_text(world, encoding="utf-8", newline="")
    (root / "人物.md").write_text(people, encoding="utf-8", newline="")
    return {
        "world_path": str(root / "世界.md"),
        "world_chars": len(world),
        "world_sha256": hashlib.sha256(world.encode("utf-8")).hexdigest(),
        "people_chars": len(people),
        "middle_offset": world.index(MIDDLE_MARK),
        "middle_mark": MIDDLE_MARK,
    }


def rules_payload_length(documents: Sequence[Any]) -> int:
    """宿主把工具结果序列化成 wire 文本时的长度（`_offloaded_tool_result` 用的同一形状）。"""

    return len(json.dumps(documents, ensure_ascii=False, separators=(",", ":"), default=str))


def artifact_ref_from_result(result: Mapping[str, Any]) -> str:
    """从宿主工具结果里取出有界视图给出的 `artifact_ref`（没有就返回空串）。"""

    details = result.get("details") if isinstance(result, Mapping) else None
    bounded = details.get("bounded_output") if isinstance(details, Mapping) else None
    if not isinstance(bounded, Mapping):
        return ""
    return str(bounded.get("artifact_id") or "")


def bounded_view_of(result: Mapping[str, Any]) -> Mapping[str, Any]:
    details = result.get("details") if isinstance(result, Mapping) else None
    bounded = details.get("bounded_output") if isinstance(details, Mapping) else None
    return bounded if isinstance(bounded, Mapping) else {}


def bounded_view_of(result: Mapping[str, Any]) -> Mapping[str, Any]:
    details = result.get("details") if isinstance(result, Mapping) else None
    bounded = details.get("bounded_output") if isinstance(details, Mapping) else None
    return bounded if isinstance(bounded, Mapping) else {}


# --- 脚本流：按「上一轮工具结果」推进，不需要真实 Provider -------------------------


def declared_tool_names(context: Any) -> set[str]:
    """这一次请求里模型实际看到的工具声明名（wire 之前的内部名）。

    声明在 transcript 的 system 消息上（`get_current_tools`），不在 context 对象上：core 的
    `TranscriptContext` 只有 messages —— 拿 `.tools` 去读只会永远读到空集。
    """

    from backend.agent_core.messages import get_current_tools

    messages = list(getattr(context, "messages", None) or ())
    names = {str(getattr(tool, "name", "")) for tool in get_current_tools(messages)}
    if names:
        return names
    return {str(getattr(tool, "name", "")) for tool in (getattr(context, "tools", None) or ())}


def tool_result_messages(context: Any) -> list[Any]:
    from backend.agent_core.types import ToolResultMessage

    return [item for item in (getattr(context, "messages", None) or ()) if isinstance(item, ToolResultMessage)]


def last_bounded_output(context: Any) -> Mapping[str, Any]:
    """transcript 里最后一条有界工具结果的 `bounded_output`（没有就空映射）。

    注意形状：宿主的网关把处理器的返回 dict **序列化进了** `content[0].text`（与
    `tests/agent_runtime/test_tool_output_offload.py#_payload` 读的是同一层），所以
    `details` 在里层 payload 里，不在消息的 `details` 上。
    """

    for message in reversed(tool_result_messages(context)):
        payload = unwrap_tool_payload(message)
        details = payload.get("details") if isinstance(payload, Mapping) else None
        bounded = details.get("bounded_output") if isinstance(details, Mapping) else None
        if isinstance(bounded, Mapping) and bounded.get("artifact_id"):
            return bounded
    return {}


def tool_result_text(message: Any) -> str:
    """工具结果给模型看的那份文本（已剥掉网关的双层包装）。"""

    payload = unwrap_tool_payload(message)
    content = payload.get("content") if isinstance(payload, Mapping) else None
    if isinstance(content, list):
        return "\n".join(
            str(block.get("text") or "") if isinstance(block, dict) else str(getattr(block, "text", "") or "")
            for block in content
        )
    return "\n".join(
        str(getattr(block, "text", "") or "") for block in (getattr(message, "content", None) or ())
    )


def unwrap_tool_payload(message: Any) -> Mapping[str, Any]:
    """还原网关那层序列化：`content[0].text` 是宿主返回值 JSON 时解开它。"""

    raw = "".join(
        str(getattr(block, "text", "") or "") for block in (getattr(message, "content", None) or ())
    )
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, Mapping) else {}


class _StaticStream:
    # 名字保留历史拼写；对外入口是模块级的 `tool_call_stream` / `text_stream`。
    """一条只发终态消息的脚本流（帧序列与 `tests/core_script.py#_frames_for` 同一形状）。

    为什么不直接用 `CoreScript`：它按"上下文里已有几条 toolResult"推还有哪些调用没发，而孩子的
    上下文里第一轮的结果已经在库里了 —— 拿它发第二轮会让第二次调用被当成"已经回过"而什么都不发。
    """

    def __init__(self, message: Any) -> None:
        from backend.agent_core.types import AssistantMessage, StopReason

        self._message = message
        start = AssistantMessage(content=[], stop_reason=StopReason.PENDING, usage=message.usage)
        self._frames = [{"type": "start", "partial": start}, {"type": "done", "partial": message}]
        self._index = 0

    def __aiter__(self) -> "_StaticStream":
        return self

    async def __anext__(self) -> dict:
        if self._index >= len(self._frames):
            raise StopAsyncIteration
        frame = self._frames[self._index]
        self._index += 1
        return frame

    async def result(self) -> Any:
        return self._message


def static_stream(message: Any) -> "_StaticStream":
    return _StaticStream(message)


def tool_call_stream(
    name: str, arguments: Mapping[str, Any] | None = None, *, call_id: str = "call-1"
) -> "_StaticStream":
    """一条只发"调用某个工具"的脚本流（每一轮发一次，用在"一次一格额度"的场景）。"""

    from backend.agent_core.types import AssistantMessage, StopReason, ToolCall

    return _StaticStream(
        AssistantMessage(
            content=[ToolCall(id=str(call_id), name=str(name), arguments=dict(arguments or {}))],
            stop_reason=StopReason.TOOL_USE,
        )
    )


def text_stream(text: str) -> "_StaticStream":
    """一条只发终态正文的脚本流。"""

    from backend.agent_core.types import AssistantMessage, StopReason, TextContent

    return _StaticStream(
        AssistantMessage(
            content=[TextContent(text=str(text))] if str(text) else [],
            stop_reason=StopReason.STOP,
        )
    )


class ReadbackScript:
    """一条按工具结果推进的脚本流：读规则 → 按引用读回中段 → 收尾。

    它不是产品代码，只在测试里用：真流一定会 `await asyncio.sleep(0)` 挂起一次（假流不挂起会把
    不收敛的循环挂在协程链里），帧序列复用 `tests/core_script.py` 的同一个解释器。
    """

    def __init__(
        self,
        *,
        final_text: str = "结论：资料中部说明顾宁十三岁入铺。",
        offset: int | None = None,
        readback_tool: str = ARTIFACT_READ_TOOL,
        first_tools: Sequence[str] = ("get_story_rules",),
    ) -> None:
        self.final_text = str(final_text)
        self.offset = offset
        self.readback_tool = str(readback_tool)
        self.first_tools = tuple(str(name) for name in first_tools)
        self.calls: list[Any] = []
        self.offsets: list[int] = []
        self._turn = 0

    async def __call__(self, model: Any, context: Any, options: Any = None) -> Any:
        from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall

        await asyncio.sleep(0)
        self.calls.append(context)
        turn = self._turn
        self._turn += 1
        if turn == 0:
            from core_script import core_script  # 测试辅助：帧序列的解释器（tests/core_script.py）

            return await core_script(call_tools=list(self.first_tools))(model, context, options)
        results = tool_result_messages(context)
        bounded = last_bounded_output(context)
        if bounded and not any(str(getattr(item, "tool_name", "")) == self.readback_tool for item in results):
            offset = self._offset_for(bounded)
            self.offsets.append(offset)
            message = AssistantMessage(
                content=[
                    ToolCall(
                        id=f"readback-{len(self.offsets)}",
                        name=self.readback_tool,
                        arguments={"artifact_ref": str(bounded["artifact_id"]), "offset": offset},
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
            return _StaticStream(message)
        return _StaticStream(
            AssistantMessage(
                content=[TextContent(text=self.final_text)] if self.final_text else [],
                stop_reason=StopReason.STOP,
            )
        )

    def _offset_for(self, bounded: Mapping[str, Any]) -> int:
        """默认从**第一个没进视图的字符**开始读：那正是 head 之后、被略去的窗口开头。

        模型就是这么走的（视图自己说略掉了多少、下一段在哪），所以夹具不直接硬写「中段句的
        下标」—— 探到它这件事本身就是要证明的行为。
        """

        if self.offset is not None:
            return int(self.offset)
        return max(0, int(bounded.get("head_chars") or 0), int(bounded.get("tail_start_chars") or 0))


__all__ = [
    "ARTIFACT_READ_TOOL",
    "CHILD_POLICY_REQUEST_CAP",
    "MARK_ELAPSED",
    "MARK_ENTRY",
    "MARK_FIFTH_YEAR",
    "MIDDLE_MARK",
    "READBACK_DEPENDENCY_REASON",
    "SITE_BUDGET",
    "SIX_CHILD_BUSINESS_TOOLS",
    "STORY_RULES_TOOL_LIMIT",
    "static_stream",
    "text_stream",
    "tool_call_stream",
    "artifact_ref_from_result",
    "bounded_view_of",
    "declared_tool_names",
    "last_bounded_output",
    "tool_result_text",
    "unwrap_tool_payload",
    "people_rule_document",
    "rule_line",
    "rules_payload_length",
    "world_rule_document",
    "write_readback_rules",
]
