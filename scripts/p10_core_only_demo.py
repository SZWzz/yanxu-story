#!/usr/bin/env python3
"""计划 §8 第 2 条要的那个**脚本**：关掉小说扩展，只用 Python core + scripted StreamFn + 普通工具跑完多轮任务。

一条命令，退出码即判定，最后一行是可核对的 JSON：

    .venv/bin/python scripts/p10_core_only_demo.py --workspace /tmp/core-only-demo

为什么要单独有它：那条行为用例（`test_a_two_turn_core_chat_needs_no_novel_tool`）证的是同一件事实，
但它跑在 pytest 里、带着夹具与共享导入路径。计划写的是「一个脚本」，所以这份东西必须能在测试进程之外
被任何人跑一遍 —— 而且它得**会失败**：`--with-novel` 那次必须非零退出，否则「今天打印了正确的 JSON」
又一次变成替身。

模型是脚本里那份 scripted StreamFn（计划点名的形状），不是真 Provider；真 Provider 可用性另出报告
（§8 第 4 条，见 `scripts/p10_provider_canary.py`），这里不拿它当证据。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

# 先装记录器再 import 宿主：「这条 runtime 路不起外部进程」要覆盖全部导入期与执行期的调用。
SPAWNS: list[str] = []
_REAL_POPEN = subprocess.Popen
_REAL_RUN = subprocess.run
_REAL_CALL = subprocess.call


def _record(name: str, args: Any) -> None:
    SPAWNS.append(f"{name}:{_describe(args)}")


def _describe(args: Any) -> str:
    if isinstance(args, (list, tuple)):
        return " ".join(str(item) for item in args)[:120]
    return str(args)[:120]


class _RecordingPopen(_REAL_POPEN):
    def __init__(self, args, *inner, **kwargs):
        _record("Popen", args)
        super().__init__(args, *inner, **kwargs)


subprocess.Popen = _RecordingPopen  # type: ignore[misc]
subprocess.run = lambda *a, **k: (_record("run", a[0] if a else k.get("args")), _REAL_RUN(*a, **k))[1]  # type: ignore[assignment]
subprocess.call = lambda *a, **k: (_record("call", a[0] if a else k.get("args")), _REAL_CALL(*a, **k))[1]  # type: ignore[assignment]

from backend.agent_core.agent_loop import AgentLoopConfig, run_agent_loop  # noqa: E402
from backend.agent_core.messages import content_text  # noqa: E402
from backend.agent_core.types import (  # noqa: E402
    AgentContext,
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_runtime.extensions import EXTENSIONS, base_only, core_tools_for, extension_of  # noqa: E402
from backend.agent_runtime.tools import argument_validator_for, stop_for_suspension  # noqa: E402
from backend.agent_tool_outcomes import ToolDeferred  # noqa: E402
from backend.agent_tools import AgentToolContext, build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402


class ScriptedModel:
    """脚本化的模型面：每次请求按预定计划回一跑，并记下它看见过的上下文。"""

    def __init__(self, plan: list[AssistantMessage]) -> None:
        self._plan = list(plan)
        self.calls: list[list[Any]] = []

    async def __call__(self, model: Any, context: Any, options: Any = None) -> "ScriptedModel":
        await asyncio.sleep(0)  # 真流一定挂起：不挂起的假流会让不收敛的循环饿死超时
        self.calls.append(list(context.messages))
        self._index = min(getattr(self, "_index", 0), len(self._plan) - 1)
        message = self._plan[self._index]
        self._index += 1
        self._current = message
        return self

    def __aiter__(self):
        async def walk():
            yield {"type": "start", "partial": self._current}
            yield {"type": "text_delta", "partial": self._current}
            yield {"type": "done", "partial": self._current}

        return walk()

    async def result(self) -> AssistantMessage:
        return self._current


class EventSink:
    def __init__(self) -> None:
        self.kinds: list[str] = []

    async def __call__(self, event: Any) -> None:
        self.kinds.append(str(getattr(event, "kind", None) or type(event).__name__))


def _assistant_with_call(call_id: str, name: str, arguments: dict) -> AssistantMessage:
    return AssistantMessage(
        content=[ToolCall(id=call_id, name=name, arguments=arguments)], stop_reason=StopReason.TOOL_USE
    )


def _final(text: str) -> AssistantMessage:
    return AssistantMessage(content=[TextContent(text=text)], stop_reason=StopReason.STOP)


async def _demo(workspace: Path, *, with_novel: bool) -> dict[str, Any]:
    (workspace / "alpha.md").write_text("海边的信号塔\n第二行\n", encoding="utf-8")
    (workspace / "beta.md").write_text("雾里的渡轮\n", encoding="utf-8")

    story_store = StoryStateStore(workspace, project_id="demo")
    context = AgentToolContext(
        project_id="demo",
        session_id="script-session",
        turn_id="script-turn",
        run_id="script-run",
        attempt_id="script-attempt",
        store=story_store,
        notes_root=workspace,
        workspace_root=workspace,
        context_snapshot={"scope": "author"},
    )
    registry = build_story_tool_registry()
    enabled = tuple(extension.name for extension in EXTENSIONS) if with_novel else base_only()
    tools = core_tools_for(registry, context, enabled=enabled)
    visible = sorted(spec.name for spec in tools)
    novel_visible = sorted(name for name in visible if _is_novel(registry, name))

    model = ScriptedModel(
        [
            _assistant_with_call("call-1", "read_file", {"path": "alpha.md"}),
            _assistant_with_call("call-2", "list_directory", {}),
            _final("两份文件共 3 行正文，目录里有 alpha.md 与 beta.md。"),
        ]
    )
    config = AgentLoopConfig(
        stream_fn=model,
        tools=tools,
        argument_validator=argument_validator_for(registry),
        should_stop_after_turn=stop_for_suspension,
    )
    sink = EventSink()
    new_messages = await run_agent_loop(
        [UserMessage(content="读 alpha.md，然后列出目录里的文件，最后用一句话回答")],
        AgentContext(messages=[], tools=tools),
        config,
        None,
        sink,
    )

    steps = [
        {
            "tool": message.tool_name,
            "is_error": bool(message.is_error),
            "chars": len(content_text(message.content)),
        }
        for message in new_messages
        if isinstance(message, ToolResultMessage)
    ]
    assistants = [message for message in new_messages if isinstance(message, AssistantMessage)]
    last = assistants[-1] if assistants else None
    return {
        "novel_extension_enabled": bool(with_novel),
        "enabled_extensions": sorted(enabled),
        "visible_tools": visible,
        "novel_tools_visible_to_model": novel_visible,
        "model_calls": len(model.calls),
        "tool_steps": steps,
        "final_text": content_text(last.content) if last is not None else "",
        "final_stop_reason": getattr(getattr(last, "stop_reason", None), "value", None) if last is not None else None,
        "event_tail": sink.kinds[-6:],
        "event_kinds": sorted(set(sink.kinds)),
        "pydantic_ai_imported": "pydantic_ai" in sys.modules,
        "agent_harness_imported": "backend.agent_harness" in sys.modules,
        "subprocess_spawns": list(SPAWNS),
        "node_on_path": shutil.which("node") is not None,
        "core_modules": sorted(name for name in sys.modules if name.startswith("backend.agent_core")),
        "workspace": str(workspace),
    }


def _is_novel(registry, name: str) -> bool:
    try:
        definition = registry.get(name)
    except Exception:  # noqa: BLE001 - 看不见定义的工具按「不属于小说」处理不了，交给下面的判定
        return False
    extension = extension_of(definition)
    return extension is not None and extension.name == "novel"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StoryIDE §8 第 2 条：core-only 多轮任务演示")
    parser.add_argument("--workspace", default="", help="工作目录（默认建一个临时目录）")
    parser.add_argument("--with-novel", action="store_true", help="故意开着小说扩展：这条命令应当以退出码 1 拒绝")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace).resolve() if args.workspace else Path(tempfile.mkdtemp(prefix="core-only-demo-"))
    workspace.mkdir(parents=True, exist_ok=True)
    payload = asyncio.run(_demo(workspace, with_novel=args.with_novel))

    if payload["novel_tools_visible_to_model"]:
        print(
            "拒绝：模型看见了小说扩展的工具，这条验收要求关掉小说 —— "
            f"novel tools = {payload['novel_tools_visible_to_model']}",
            file=sys.stderr,
        )
        print(json.dumps(payload, ensure_ascii=False))
        return 1
    if payload["model_calls"] < 3 or len(payload["tool_steps"]) < 2:
        print("拒绝：这不是一次多轮任务（模型没被叫够次数，或工具结果没回到模型）", file=sys.stderr)
        print(json.dumps(payload, ensure_ascii=False))
        return 1
    if payload["pydantic_ai_imported"] or payload["subprocess_spawns"]:
        print("拒绝：这条 runtime 路依赖了已移除的模型循环或外部进程", file=sys.stderr)
        print(json.dumps(payload, ensure_ascii=False))
        return 1
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
