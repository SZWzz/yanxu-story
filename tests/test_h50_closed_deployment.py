"""H50-05/06（AC20）：部署关闭后，旧绑定不能再派发。

风险点：`bindings` 是事先解析好的（关闭前），如果闸门只看指纹是否漂移，关闭后仍可能放行——
那就等于"已经撤掉的部署还能派发"。这里把事实钉住。
"""

from __future__ import annotations

import asyncio

from backend.agent_runtime.execution_binding import (
    HostExecutionBindingResolver,
    make_dispatch_guard,
)
from test_h50_execution_binding import _request, _with_deployment


def test_a_closed_deployment_refuses_further_dispatch(tmp_path) -> None:  # noqa: ANN001
    observed: dict = {}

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
        observed["before"] = guard()
        assert observed["before"] == "", "关闭前应当放行"

        await deployment.aclose()
        observed["after"] = guard()

    # `_with_deployment` 自己就用 asyncio.run 跑完 body（同步返回）。
    _with_deployment(tmp_path, body)
    # 记录实测：空串表示"关闭后仍然放行"（那就是缺口，不能写成通过）。
    assert observed["after"] == "deployment_closed", observed["after"]
    assert observed["before"] == ""
