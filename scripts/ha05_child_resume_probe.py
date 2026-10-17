#!/usr/bin/env python3
"""HA05 S3b 的入口诊断：`child_wait` 挂起 → 解析交互 → 恢复，工具还在不在声明里。

这是一个**诊断仪器**，不是产品路径：它用一个测试专用、只挂起不干活的工具（`kind=child_wait`）跑一遍
「提交 → 挂起 → 服务端解析那一笔 → 恢复」，并打印 checkpoint 里的 exposure manifest、挂起项的种类，
以及每次请求**声明**的工具集（从 system 消息读，见 `backend.agent_core.messages#get_current_tools`）。

用法：`.venv/bin/python scripts/ha05_child_resume_probe.py`
退出码：0 读数打印完毕（不表示通过/失败，读数是给人看的）；2 环境阻塞。

读数的用途见 `docs/implementation/standalone-harness-adoption-contracts.md` §18：重做模型侧委派工具之前，
先用它确认「挂起工具的 manifest 会保留、恢复时仍然被声明」。全部在临时 vault 里跑，不碰真实
`data/.storyide/`，也不调用任何真实 Provider。
"""

import asyncio
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from pydantic import BaseModel
from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, ToolResultMessage
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolRegistry, ToolDefinition, build_story_tool_registry
from backend.agent_tool_outcomes import ToolDeferred
from backend.story_state import StoryStateStore
from core_script import CoreScript


class _Args(BaseModel):
    note: str = "x"


async def _defer(_context, _args):
    raise ToolDeferred("等待子任务", metadata={"kind": "child_wait", "child_run_id": "child-probe-1"})


class _Script(CoreScript):
    def __init__(self):
        super().__init__(output_text="拿到结论了。")
        self.seen_tool_names: list[list[str]] = []

    def _next_message(self, context):
        from backend.agent_core.messages import get_current_tools

        declared = get_current_tools(list(getattr(context, "messages", []) or []))
        self.seen_tool_names.append(sorted({str(getattr(item, "name", "")) for item in declared}))
        answered = sum(1 for item in context.messages if isinstance(item, ToolResultMessage))
        if answered == 0:
            return AssistantMessage(
                content=[ToolCall(id="probe-1", name="probe_delegate", arguments={"note": "x"})],
                stop_reason=StopReason.TOOL_USE,
            )
        return AssistantMessage(content=[TextContent(text=self.output_text)], stop_reason=StopReason.STOP)


def build_registry() -> AgentToolRegistry:
    base = build_story_tool_registry()
    probe = ToolDefinition(
        name="probe_delegate",
        description="probe",
        args_model=_Args,
        category="agent.delegation",
        access="read",
        sequential=True,
        handler=_defer,
    )
    return AgentToolRegistry([*base.definitions(), probe])


def main() -> int:
    script = _Script()
    tmp = Path(tempfile.mkdtemp())
    notes = tmp / "notes"; notes.mkdir()
    story = StoryStateStore(tmp / "vault", project_id="alpha")
    service = AgentService(
        lambda _p: story,
        lambda _p: notes,
        stream_fn_factory=lambda **_k: script,
        registry_factory=build_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="auto")

    async def drive():
        submitted = await service.submit_message("alpha", session["id"], request_id="probe", content="委派一件事")
        tid = submitted.turn["id"]
        for _ in range(300):
            turn = next(r for r in service.timeline("alpha", session["id"])["turns"] if r["id"] == tid)
            if turn["status"] in {"waiting_user", "failed", "succeeded"}:
                break
            await asyncio.sleep(0.01)
        print("after submit:", turn["status"])
        journal = AgentStore(story)
        checkpoint = journal.load_checkpoint_record(tid)
        payload = (checkpoint or {}).get("payload") or {}
        manifest = payload.get("tool_exposure_manifest") or {}
        print("checkpoint has manifest:", bool(manifest))
        print("checkpoint manifest selected (first 8):", (manifest.get("selected_tool_names") or [])[:8])
        print("probe tool in manifest:", "probe_delegate" in set(manifest.get("selected_tool_names") or []))
        printed = False
        pending = turn.get("pending_interaction") or {}
        for msg in (pending.get("items") or []):
            print("pending item kind:", msg.get("kind"), "tool:", msg.get("tool_name"), "interaction:", msg.get("interaction_id"))
            printed = True
        if not printed:
            print("no pending items")
        # 模拟驱动把孩子的结果写回去，让恢复那一跑真的跑起来。
        journal = AgentStore(story)
        interactions = journal.list_interactions(tid, include_resolved=True)
        target = next(item for item in interactions if item.get("kind") == "child_wait")
        resolved = journal.resolve_interaction(
            turn_id=tid,
            interaction_id=str(target["id"]),
            decision={
                "child_run_id": "child-probe-1",
                "child_status": "succeeded",
                "result": {"findings": "PROBE-FINDINGS", "sources": ["entity-1"]},
                "source": {"child_run_id": "child-probe-1"},
                "version": {"entity-1": "rev-1"},
            },
        )
        print("resolved:", bool(resolved.get("resume_attempt")), "idempotent:", resolved.get("idempotent"))
        for _ in range(400):
            current = next(r for r in service.timeline("alpha", session["id"])["turns"] if r["id"] == tid)
            if current["status"] in {"succeeded", "failed", "waiting_user"}:
                break
            await asyncio.sleep(0.01)
        print("after resume:", current["status"], current.get("error_code"), (current.get("error_message") or "")[:120])
        return tid

    tid = asyncio.run(drive())
    print("requests:", len(script.seen_tool_names))
    for index, names in enumerate(script.seen_tool_names):
        print(f"  request {index}: {len(names)} tools; probe_delegate present: {'probe_delegate' in names}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
