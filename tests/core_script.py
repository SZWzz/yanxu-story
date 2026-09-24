"""0.6.0 P09 引擎迁移期的服务面夹具：脚本流 + 「造一份旧状态」。

`core_script` 把 `TestModel` 那份声明式脚本翻译成 Python core 的 `stream_fn`。新会话默认绑到
core，于是「过服务面」的既有用例（审批、规划、记忆、重建、工作流）必须在引擎这一侧看见
**同一条脚本**。这些用例的意图本来就是「先调这几个工具，最后说这句话」，`TestModel` 只是
那份声明的一个解释器 —— 所以这里再造一个解释器，而不是逐条重写用例，也不是把用例退回旧引擎
（那等于用假绿灯换掉「不退化」这条验收）。

`seed_legacy_history` 是给「必须留在旧引擎上」的用例用的：引擎由 `decide_engine` 按库里的
状态判定，测试**不能**靠「只传哪一个工厂」来选引擎。要验证旧引擎那条路，就得真的造出一份
0.6.0 之前的旧状态 —— 这本身就是 P09 要支持的场景，不是测试后门。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Mapping, Sequence

from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
)

__all__ = ["CoreScript", "core_script", "required_args", "sample_value", "seed_legacy_history"]


class CoreScript:
    """一条可重复调用的脚本流：先按声明调工具，工具结果齐了就给出收尾文本。"""

    def __init__(
        self,
        *,
        call_tools: Sequence[str] = (),
        output_text: str = "",
        args_for: Mapping[str, Mapping[str, Any]] | None = None,
        error: str | None = None,
        aborted: bool = False,
        waits_for_stop: bool = False,
    ) -> None:
        if error is not None and not error.strip():
            raise ValueError("error 要么为 None 要么是非空字符串：空串会被终态解析成 agent_failed")
        if waits_for_stop and aborted:
            raise ValueError("waits_for_stop 与 aborted 是两条不同的终态，别叠在一起")
        self.call_tools = [str(name) for name in call_tools]
        self.output_text = output_text
        self.args_for = {str(k): dict(v) for k, v in (args_for or {}).items()}
        self.error = error
        self.aborted = aborted
        self.waits_for_stop = waits_for_stop
        self.entered = False
        self.calls: list[Any] = []
        self._message: AssistantMessage | None = None
        self._frames: list[dict] = []
        self._index = 0

    @property
    def requested_names(self) -> list[str]:
        """模型实际请求过的工具名，按发生顺序 —— 用例用它核对「只问了该问的」。"""
        return [call.name for call in (self._message.content if self._message else []) if _is_call(call)]

    async def __call__(self, _model: Any, context: Any, options: Any = None) -> "CoreScript":
        # 真流一定会挂起。假流不挂起时，一个不收敛的循环能把控制权一直攥在协程链里，
        # 连 `asyncio.wait_for` 都饿死（本仓库因此「整套测试卡死」过两次）。
        await asyncio.sleep(0)
        self.calls.append(context)
        self.entered = True
        if self.waits_for_stop:
            self._message = await _await_stop(options)
            self._frames = _frames_for(self._message)
            self._index = 0
            return self
        self._message = self._next_message(context)
        self._frames = _frames_for(self._message)
        self._index = 0
        return self

    def _next_message(self, context: Any) -> AssistantMessage:
        if self.aborted:
            return AssistantMessage(content=[], stop_reason=StopReason.ABORTED, error_message="作者已停止")
        if self.error is not None:
            return AssistantMessage(content=[], stop_reason=StopReason.ERROR, error_message=self.error)
        messages = list(getattr(context, "messages", []) or [])
        answered = sum(1 for item in messages if isinstance(item, ToolResultMessage))
        outstanding = self.call_tools[answered:]
        if outstanding:
            declared = {tool.name: tool for tool in (getattr(context, "tools", None) or [])}
            blocks: list[Any] = []
            for offset, name in enumerate(outstanding):
                index = answered + offset
                args = self.args_for.get(name)
                if args is None:
                    args = required_args(getattr(declared.get(name), "parameters", None))
                blocks.append(ToolCall(id=f"call-{index}", name=name, arguments=dict(args)))
            return AssistantMessage(content=blocks, stop_reason=StopReason.TOOL_USE)
        return AssistantMessage(
            content=[TextContent(text=self.output_text)] if self.output_text else [],
            stop_reason=StopReason.STOP,
        )

    def __aiter__(self) -> "CoreScript":
        return self

    async def __anext__(self) -> dict:
        if self._index >= len(self._frames):
            raise StopAsyncIteration
        frame = self._frames[self._index]
        self._index += 1
        return frame

    async def result(self) -> AssistantMessage:
        if self._message is None:
            raise RuntimeError("流必须先被调用一次才有终态消息")
        return self._message


def core_script(**kwargs: Any) -> CoreScript:
    return CoreScript(**kwargs)


async def _await_stop(options: Any) -> AssistantMessage:
    """等到宿主把这一回合停下，再交出 ABORTED 终态 —— 真适配器就是这么表现的。

    拿不到 signal 就立刻失败：一条永远等不到的假流会把用例挂死，而挂死不是失败。
    """
    signal = options.get("signal") if isinstance(options, Mapping) else None
    if signal is None:
        raise RuntimeError("waits_for_stop 需要宿主把 cancellation signal 递进来")
    while not bool(getattr(signal, "cancelled", False)):
        await asyncio.sleep(0.005)
    return AssistantMessage(content=[], stop_reason=StopReason.ABORTED, error_message="作者已停止")


def _frames_for(message: AssistantMessage) -> list[dict]:
    """把终态消息摊成 core 认得的帧序列：`start` → 逐段 `text_delta` → `done`。

    没有 `text_delta` 就没有 `assistant_message_delta` 产品事件，而「服务把流式投影落库」
    这一整批用例验的就是它 —— 一条不发帧的假流会让那批用例悄悄失去对象。
    """
    text = "".join(
        str(getattr(block, "text", "") or "")
        for block in message.content
        if getattr(block, "type", None) == "text"
    )
    if message.stop_reason is not StopReason.STOP or not text:
        return [{"type": "start", "partial": _snapshot(message, "")}, {"type": "done", "partial": message}]
    pieces = _chunks(text)
    frames: list[dict] = [{"type": "start", "partial": _snapshot(message, "")}]
    for index in range(len(pieces)):
        so_far = "".join(pieces[: index + 1])
        frames.append(
            {
                "type": "text_delta",
                "partial": _snapshot(message, so_far),
                "text_delta": pieces[index],
            }
        )
    frames.append({"type": "done", "partial": message})
    return frames


def _chunks(text: str) -> list[str]:
    """按空格切词、空格回到词尾；单个长词则对半切 —— 与 `TestModel` 的分法一致。"""
    *words, last_word = text.split(" ")
    pieces = [f"{word} " for word in words]
    pieces.append(last_word)
    if len(pieces) == 1 and len(text) > 2:
        middle = len(text) // 2
        pieces = [text[:middle], text[middle:]]
    return pieces


def _snapshot(message: AssistantMessage, text_so_far: str) -> AssistantMessage:
    """快照只带到目前为止的文本：core 按上游语义把 `partial` 当浅拷贝快照用。"""
    return AssistantMessage(
        content=[TextContent(text=text_so_far)] if text_so_far else [],
        stop_reason=StopReason.PENDING,
        usage=message.usage,
    )


def required_args(schema: Any) -> dict[str, Any]:
    """按 JSON Schema 的必填项生成参数；缺声明时返回空 dict，由 args_model 的默认值补全。"""
    if not isinstance(schema, Mapping):
        return {}
    properties = schema.get("properties")
    required = schema.get("required") or []
    if not isinstance(properties, Mapping):
        return {}
    return {
        str(name): sample_value(properties.get(name))
        for name in required
        if isinstance(name, str) and isinstance(properties.get(name), Mapping)
    }


def sample_value(schema: Mapping[str, Any], depth: int = 0) -> Any:
    """一个必填项的样例值：默认值优先，其次枚举，最后按类型给一个非空值。

    刻意不「猜得更像」：夹具要的是能通过 `args_model` 校验的确定值，越像真数据越难看懂失败。
    """
    if "default" in schema:
        return schema["default"]
    if "const" in schema:
        return schema["const"]
    choices = schema.get("enum")
    if isinstance(choices, Sequence) and not isinstance(choices, (str, bytes)) and choices:
        return choices[0]
    branches = schema.get("anyOf") or schema.get("oneOf") or schema.get("allOf")
    if isinstance(branches, Sequence) and branches:
        for branch in branches:
            if isinstance(branch, Mapping) and branch.get("type") != "null":
                return sample_value(branch, depth + 1)
    if depth > 3:
        return None
    kind = schema.get("type")
    if isinstance(kind, Sequence):
        kind = next((item for item in kind if item != "null"), "string")
    if kind is None:
        kind = "object" if isinstance(schema.get("properties"), Mapping) else "string"
    if kind == "string":
        return "样例"
    if kind in ("integer", "number"):
        return 1
    if kind == "boolean":
        return True
    if kind == "array":
        items = schema.get("items")
        return [] if not isinstance(items, Mapping) else [sample_value(items, depth + 1)]
    if kind == "object":
        return required_args(schema)
    return "样例"


LEGACY_HISTORY_JSON = json.dumps(
    [
        {
            "kind": "request",
            "instructions": "StoryIDE assistant",
            "parts": [{"part_kind": "user-prompt", "content": "0.6.0 之前的一次提问"}],
        }
    ]
)


def seed_legacy_history(store: Any, session_id: str, *, project_id: str = "alpha") -> None:
    """给会话写一份旧引擎的 `message_history_json`：P09 的判据据此把它留在旧引擎上。

    只写旧列、不建额外回合 —— 用例里 `timeline["turns"][0]` 必须还是这一次提交的那一回合。
    """
    with store._connect() as connection:  # noqa: SLF001 - 夹具就是要在库的形状上做手脚
        connection.execute(
            "UPDATE agent_v2_sessions SET message_history_json = ? WHERE id = ? AND project_id = ?",
            (LEGACY_HISTORY_JSON, session_id, project_id),
        )


def _is_call(block: Any) -> bool:
    return getattr(block, "type", None) == "toolCall" or isinstance(block, ToolCall)


class StubCoreHarness:
    """交给 `AgentService` 的核心引擎替身：按事先写好的 `CoreRunOutcome` 交回，可先吐几个宿主事件。

    为什么要它：有几条性质属于**服务怎么消化引擎的返回值** —— 「引擎说 completed 却没正文」
    必须失败、「答案只在完成事件里」也必须被 durable 回合接住。用真引擎测这些，会把引擎的
    偶然行为一起钉住；用这个桩则两条断言在 P09/P10 换引擎时一个字都不用改。
    构造签名与真引擎一致（`registry` 位置参数 + `stream_fn` / `instructions_for` 关键字），
    所以服务侧的接线本身就是被测的一部分。
    """

    def __init__(self, registry: Any, *, outcome: Any, events: Sequence[Any] = ()) -> None:
        self.registry = registry
        self.outcome = outcome
        self.events = tuple(events)
        self.calls: list[dict[str, Any]] = []

    async def run(self, **kwargs: Any) -> Any:
        return await self._replay(**kwargs)

    async def resume(self, **kwargs: Any) -> Any:
        return await self._replay(**kwargs)

    async def _replay(self, **kwargs: Any) -> Any:
        await asyncio.sleep(0)
        self.calls.append(kwargs)
        on_event = kwargs.get("on_event")
        if on_event is not None:
            for event in self.events:
                await on_event(event)
        return self.outcome


def stub_core_harness(*, outcome: Any, events: Sequence[Any] = ()) -> Any:
    """`AgentService` 里 `CoreHarness` 的替换工厂（kwargs 原样收下，测试只关心交回什么）。"""

    instances: list[StubCoreHarness] = []

    def factory(registry: Any, **_kwargs: Any) -> StubCoreHarness:
        harness = StubCoreHarness(registry, outcome=outcome, events=events)
        instances.append(harness)
        return harness

    factory.instances = instances  # type: ignore[attr-defined]
    return factory
