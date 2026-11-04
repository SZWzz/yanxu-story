"""H50-06（AC20/23）：派发钩子在**模型调用前**拒绝，且拒绝靠异常（返回值会被丢掉）。"""

from __future__ import annotations

import asyncio

import pytest

from backend.agent_runtime.execution_binding import (
    ExecutionBindingRefused,
    HostExecutionBindingResolver,
    make_dispatch_guard,
    refusing_dispatch_hook,
)
from backend.agent_runtime.step_execution import execute_step
from test_h50_execution_binding import _request, _with_deployment


def test_a_closed_deployment_stops_the_model_call_before_it_happens(tmp_path) -> None:  # noqa: ANN001
    calls: list[int] = []

    async def body(deployment, facts, context, registry) -> None:  # noqa: ANN001
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint
        )
        binding = await resolver.resolve(_request(deployment_fingerprint=deployment.fingerprint))
        guard = make_dispatch_guard(
            binding,
            facts_for=lambda: facts,
            deployment_fingerprint=deployment.fingerprint,
            deployed_open=lambda: deployment.state.value != "closed",
        )
        await deployment.aclose()

        class _Stream:
            async def __call__(self, model, ctx, options=None):  # noqa: ANN001
                calls.append(1)
                raise AssertionError("关闭的部署不该走到模型调用")

        with pytest.raises(ExecutionBindingRefused):
            await execute_step(
                type("S", (), {"save_run": None})(),
                binding=binding,
                manifest=type("M", (), {"materials": ()})(),
                session_id="session-1",
                stream_fn=_Stream(),
                tools=[],
                before_model_dispatch=refusing_dispatch_hook(guard),
                run_id="run-hook",
            )

    _with_deployment(tmp_path, body)
    assert calls == [], "钩子必须在 Provider 之前拒绝"
