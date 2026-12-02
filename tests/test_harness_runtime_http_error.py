"""Harness 发行物不一致时的 HTTP 契约（2026-11-24 harness 连接层审计 P1）。

`harness_runtime.py` 精心构造了诊断消息：装了什么、要求什么、缺哪项、怎么修。
但 `_agent_http_error` 不认识 `HarnessRuntimeMismatch`，它落到兜底分支变成
`500 "Agent service failed"` —— 那句诊断**传不出去**，等于没写。

这是**部署错误**，不是运行时故障：作者/运维看到「Agent service failed」完全无法定位，
而真实原因（装错 wheel）是一句话就能修的。所以：

1. 状态码是 **503**（服务不可用），不是 500（服务内部错误）；
2. 正文带 `code: "harness_runtime_mismatch"` 与**完整**诊断消息；
3. 不吞掉修复提示。
"""

from __future__ import annotations

import pytest

from backend.agent_runtime.harness_runtime import HarnessRuntimeMismatch
from backend.http.routers.agent import _agent_http_error


def test_a_harness_mismatch_is_503_not_500():
    error = HarnessRuntimeMismatch(
        "yanxu-harness 发行物与这个构建的契约不一致 —— 装的是 0.4.0，这个构建写对的是 0.5.0a1。"
        "请重装：python scripts/build_harness_wheel.py"
    )
    result = _agent_http_error(error)

    assert result.status_code == 503, "发行物不一致是「服务不可用」，不是「服务内部错误」"


def test_the_diagnostic_message_survives_to_the_client():
    """诊断消息必须原样传出去 —— 它写了装了什么、要求什么、怎么修。"""
    message = (
        "yanxu-harness 发行物与这个构建的契约不一致 —— 装的是 0.4.0，这个构建写对的是 0.5.0a1；"
        "缺模块：yanxu_harness.plans。请重装：python scripts/build_harness_wheel.py"
    )
    result = _agent_http_error(HarnessRuntimeMismatch(message))

    detail = result.detail
    assert isinstance(detail, dict), "要给机器可读的 code，不能只给一句话"
    assert detail["code"] == "harness_runtime_mismatch"
    assert detail["message"] == message
    # 三件关键事实都要在
    assert "0.4.0" in detail["message"]
    assert "0.5.0a1" in detail["message"]
    assert "build_harness_wheel" in detail["message"]


def test_an_unrelated_error_still_falls_back_to_500():
    """兜底分支不能被这次改动放宽 —— 未知异常仍然是 500，且不泄漏内部细节。"""
    result = _agent_http_error(RuntimeError("内部细节不该泄漏"))

    assert result.status_code == 500
    assert result.detail == "Agent service failed"


def test_a_harness_mismatch_keeps_its_diagnosis_in_the_turn_failure():
    """回合失败分类也要保留诊断（2026-11-24 harness 连接层审计 P1 的第二半）。

    `HarnessRuntimeMismatch` 实际是在 `_run_turn`（后台任务）里抛的 ——
    它落到 `_classify_failure` 的兜底 `agent_failed / "Agent 运行失败…"`，
    诊断同样被吞。作者在时间线上看到的必须是「发行物装错了，怎么修」。
    """
    from backend.agent_service import AgentService

    message = (
        "yanxu-harness 发行物与这个构建的契约不一致 —— 装的是 0.4.0，这个构建写对的是 0.5.0a1。"
        "请重装：python scripts/build_harness_wheel.py"
    )
    code, detail = AgentService._classify_failure(HarnessRuntimeMismatch(message))

    assert code == "harness_runtime_mismatch"
    assert "0.4.0" in detail
    assert "0.5.0a1" in detail
    assert "build_harness_wheel" in detail
