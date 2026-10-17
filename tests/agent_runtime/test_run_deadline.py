"""统一运行期限：派发前拦截、在途取消、跨进程沿用（HA02 遗留项 / PTR-R2 的宿主面）。

包内 PTR-R2 管的是「账本分类、核对、剩馀工具与后续模型请求处于同一次受限可取消的驱动」。
宿主路径上对应的是这一层：一个**绝对**期限同时管住

* 派发前的闸门（到点不发新请求，也不把这一跑记成完成）；
* 在途工作（到点取消令牌，工具等待与正在跑的请求都停）；
* 跨进程恢复（期限写进 checkpoint，批准/重启之后按原时刻停，不是每次重新起算）。

未配置期限时行为与之前完全一致（`STORYIDE_AGENT_RUN_DEADLINE_SECONDS` 未设置）。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import json

from backend.agent_runtime.checkpoint import as_record, from_record
from backend.agent_runtime.envelope import ENGINE_ID, HostOutcome, RunCheckpoint
def test_a_checkpoint_without_a_deadline_stays_without_one():
    """旧 checkpoint 没记期限 → 恢复时不设期限；不替它编一个「现在 + N 秒」。"""

    checkpoint = RunCheckpoint(
        schema_version=1,
        engine_id=ENGINE_ID,
        run_id="run-1",
        outcome=HostOutcome(status="suspended", run_id="run-1"),
    )
    record = as_record(checkpoint)
    assert record["payload"]["deadline_at"] is None
    assert from_record({**record, "schema_version": 1}).deadline_at is None


def test_an_absolute_deadline_survives_the_checkpoint_codec():
    deadline = time.time() + 120.0
    checkpoint = RunCheckpoint(
        schema_version=1,
        engine_id=ENGINE_ID,
        run_id="run-1",
        outcome=HostOutcome(status="suspended", run_id="run-1"),
        deadline_at=deadline,
    )
    restored = from_record({**as_record(checkpoint), "schema_version": 1})
    assert restored.deadline_at == deadline, "期限没有跟着 checkpoint 走，恢复就会重新起算"


def test_a_malformed_deadline_is_read_as_absent_instead_of_crashing():
    checkpoint = RunCheckpoint(
        schema_version=1,
        engine_id=ENGINE_ID,
        run_id="run-1",
        outcome=HostOutcome(status="suspended", run_id="run-1"),
    )
    record = as_record(checkpoint)
    record["payload"]["deadline_at"] = "soon"
    assert from_record({**record, "schema_version": 1}).deadline_at is None
    with pytest.raises(TypeError):
        RunCheckpoint(
            schema_version=1,
            engine_id=ENGINE_ID,
            run_id="run-1",
            outcome=HostOutcome(status="suspended", run_id="run-1"),
            deadline_at="soon",  # type: ignore[arg-type]
        )


# --- 运行时的三道闸 ---------------------------------------------------------

from dataclasses import replace
from typing import Any

from backend.agent_core.types import AgentContext
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition
from backend.story_state import StoryStateStore
from pydantic import BaseModel

import asyncio
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import stepping  # noqa: E402


def _run(coro: Any) -> Any:
    async def guard() -> Any:
        return await asyncio.wait_for(coro, timeout=10)

    return asyncio.run(guard())


class _Sink:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def __call__(self, event: Any) -> None:
        self.events.append(event)


def _text(value: str):
    from backend.agent_core.types import TextContent

    return TextContent(text=value)


def _said(*blocks: Any, stop: Any = None):
    from backend.agent_core.types import AssistantMessage, StopReason, Usage

    return AssistantMessage(
        content=list(blocks),
        stop_reason=StopReason.STOP if stop is None else stop,
        usage=Usage(),
    )


def _context(tmp_path: Path) -> AgentToolContext:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=story,
        notes_root=tmp_path,
        workspace_root=tmp_path,
    )


def test_an_expired_deadline_sends_no_request_and_never_reports_completion(tmp_path):
    calls: list[Any] = []

    def provider(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        return stepping(_said(_text("不应该跑到这里。")))

    harness = CoreHarness(AgentToolRegistry(), stream_fn=provider, run_deadline_seconds=60.0)
    sink = _Sink()
    # 显式给一个已经过去的绝对期限：恢复路径就是这么沿用原期限的，这条测的是派发口的闸门。
    outcome = _run(
        harness.run(
            prompt="做点什么",
            context=_context(tmp_path),
            on_event=sink,
            deadline_at=time.time() - 1.0,
        )
    )

    assert calls == [], "期限已过还在发模型请求"
    assert outcome.status == "failed", outcome
    assert "max_runtime_exceeded" in json.dumps(outcome.detail, ensure_ascii=False)
    assert [event.type for event in sink.events if event.type == "request_budget"], "期限拦截没有留下事件"


def test_a_deadline_that_has_not_arrived_changes_nothing(tmp_path):
    calls: list[Any] = []

    def provider(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        return stepping(_said(_text("按期限顺利完成。")))

    harness = CoreHarness(AgentToolRegistry(), stream_fn=provider, run_deadline_seconds=60.0)
    outcome = _run(harness.run(prompt="做点什么", context=_context(tmp_path), on_event=_Sink()))

    assert outcome.status == "completed", outcome
    assert len(calls) == 1
    assert harness.deadline_at is not None and harness.deadline_at > time.time()


def test_without_a_configured_deadline_the_harness_records_none(tmp_path):
    harness = CoreHarness(AgentToolRegistry(), stream_fn=lambda *a, **k: stepping(_said(_text("好。"))))
    assert harness.deadline_at is None
    assert CoreHarness(AgentToolRegistry(), stream_fn=lambda *a, **k: None, run_deadline_seconds=0).deadline_at is None


def test_the_watchdog_cancels_the_token_when_the_deadline_passes():
    from backend.agent_core.cancellation import CancellationToken

    token = CancellationToken("run-1")
    harness = CoreHarness(AgentToolRegistry(), stream_fn=lambda *a, **k: None, run_deadline_seconds=0.05)
    harness._deadline_at = time.time() + 0.05  # noqa: SLF001

    async def drive() -> None:
        task = harness._arm_deadline(token)  # noqa: SLF001
        assert task is not None
        await asyncio.wait_for(token.wait_cancelled(), timeout=5)
        task.cancel()

    asyncio.run(drive())
    assert token.cancelled and token.reason == "max_runtime_exceeded"


def test_the_service_enforces_the_configured_deadline_end_to_end(tmp_path):
    """服务面：配上期限之后，到点的那一跑既不发请求，也不以「成功」收尾。"""

    from backend.agent_service import AgentService
    from backend.agent_tools import build_story_tool_registry
    from core_script import core_script

    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    stream = core_script(output_text="不应该跑到这里。")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
        agent_run_deadline_seconds=0.0001,
    )
    session = service.create_session("alpha")

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="deadline-e2e", content="做点什么"
        )
        for _ in range(400):
            turn = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == submitted.turn["id"]
            )
            if turn["status"] in {"succeeded", "failed", "cancelled", "waiting_user"}:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError("turn did not settle")

    turn = asyncio.run(drive())
    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "max_runtime_exceeded", turn
    assert stream.calls == [], "期限已到还在发模型请求"


def test_the_service_rejects_a_nonsense_deadline_setting(tmp_path):
    from backend.agent_service import AgentService
    from backend.agent_tools import build_story_tool_registry

    def build(value: float) -> AgentService:
        return AgentService(
            lambda _project_id: StoryStateStore(tmp_path / f"vault-{value}", project_id="alpha"),
            lambda _project_id: tmp_path,
            registry_factory=build_story_tool_registry,
            agent_run_deadline_seconds=value,
        )

    # 0 = 显式不设期限（与未设置同一个意思，便于用环境变量关掉它）；负数没有意义。
    assert build(0.0).agent_run_deadline_seconds is None
    with pytest.raises(ValueError):
        build(-5.0)
