"""AC32：工具入口与模型入口共用 typed 账（unit=`dispatches`）。

这三条钉住网关语义：拿不到派发权零调用；成功结算；校验失败（未真正派发）释放。
真实 Plan 路径的计数对账在 `test_hup_plan_execution.py`。
"""

from __future__ import annotations

import asyncio
import dataclasses
import tempfile
from pathlib import Path

import pytest

from backend.agent_runtime.harness_gateway import HarnessToolPath
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore
from yanxu_harness.tools.outcomes import ToolRejected


class _Meter:
    def __init__(self, *, allow: bool = True) -> None:
        self.allow = allow
        self.calls: list[str] = []

    async def reserve(self, *, dispatch_identity: str, request_instance: str):
        self.calls.append("reserve")
        return object() if self.allow else None

    async def settle(self, reservation, **_kwargs) -> None:
        self.calls.append("settle")

    async def release(self, reservation, **_kwargs) -> None:
        self.calls.append("release")

    async def unknown(self, reservation, _reason: str) -> None:
        self.calls.append("unknown")


def _context(tmp_path: Path, meter) -> AgentToolContext:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    story.create_project(project_id="alpha", name="Alpha")
    base = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=story,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"scope": "author"},
        authorization_mode="ask",
    )
    return dataclasses.replace(base, dispatch_meter=meter)


def test_a_tool_dispatch_reserves_and_settles_on_the_typed_ledger(tmp_path: Path) -> None:
    meter = _Meter()
    result = asyncio.run(
        HarnessToolPath(build_story_tool_registry()).invoke(
            "calculate", _context(tmp_path, meter), "call-1", {"expression": "1+1"}
        )
    )
    assert result, result
    assert meter.calls == ["reserve", "settle"], meter.calls


def test_without_a_dispatch_right_the_tool_never_runs(tmp_path: Path) -> None:
    meter = _Meter(allow=False)
    with pytest.raises(ToolRejected) as excinfo:
        asyncio.run(
            HarnessToolPath(build_story_tool_registry()).invoke(
                "write_file",
                _context(tmp_path, meter),
                "call-2",
                {"path": "should-not-exist.md", "content": "no"},
            )
        )
    assert "budget_refused" in str(excinfo.value)
    assert meter.calls == ["reserve"], meter.calls
    assert not (tmp_path / "should-not-exist.md").exists()


def test_invalid_arguments_release_instead_of_consuming_a_dispatch(tmp_path: Path) -> None:
    from yanxu_harness.tools.outcomes import ToolArgsInvalid

    meter = _Meter()
    with pytest.raises(ToolArgsInvalid):
        asyncio.run(
            HarnessToolPath(build_story_tool_registry()).invoke(
                "read_file", _context(tmp_path, meter), "call-3", {}
            )
        )
    assert meter.calls == ["reserve", "release"], meter.calls


def test_a_plain_temp_store_is_enough_to_build_the_context(tmp_path: Path) -> None:
    meter = _Meter()
    context = _context(tmp_path, meter)
    assert context.dispatch_meter is meter
    assert context.project_id == "alpha"
    assert tempfile.gettempdir()
