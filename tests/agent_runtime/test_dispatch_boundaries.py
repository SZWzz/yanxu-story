"""Dispatch accounting begins before an adapter returns its first stream."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from backend.agent_core.types import AgentContext, Model, UserMessage
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import AgentToolRegistry


@pytest.mark.parametrize("failure", ["sync", "async", "event", "cancel"])
def test_reserved_dispatch_is_unknown_when_stream_setup_aborts(failure):
    meter = AsyncMock()
    meter.reserve.return_value = "reservation"
    meter.unknown.side_effect = OSError("secondary ledger failure")

    async def open_stream():
        if failure == "cancel":
            raise asyncio.CancelledError()
        if failure == "async":
            raise TimeoutError("adapter details")
        return object()

    def adapter(*_args):
        if failure == "sync":
            raise TimeoutError("adapter details")
        return open_stream()

    async def sink(event):
        if failure == "event" and event.status == "dispatched":
            raise TimeoutError("adapter details")

    model = Model(id="m", provider="openai", context_window=100_000, max_output_tokens=1024)
    harness = CoreHarness(AgentToolRegistry(), stream_fn=adapter, dispatch_meter=meter, model=model)
    dispatch = harness._budgeted_stream_fn(sink)
    error = asyncio.CancelledError if failure == "cancel" else TimeoutError
    with pytest.raises(error):
        asyncio.run(dispatch(model, AgentContext(messages=[UserMessage(content="hello")], tools=[])))

    meter.reserve.assert_awaited_once()
    meter.unknown.assert_awaited_once_with("reservation", f"dispatch outcome unknown: {error.__name__}")
    meter.settle.assert_not_awaited()
    meter.release.assert_not_awaited()
