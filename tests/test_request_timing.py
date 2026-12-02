"""请求耗时与慢查询日志（2026-11-23 后端审计 P2-1 / P2-2）。

审计发现：中间件只有 CORS / GZip / Session / RuntimeBinding。uvicorn 默认 access log
只记状态码，**不记耗时** —— 线上变慢时无法定位是哪个端点。`agent_v2_events` 98,590 行、
`agent.sqlite3` 392MB，也没有任何 SQL 耗时埋点。

这两条门禁钉住「慢的时候能看见」：
1. 每个请求都记一条耗时日志（方法、路径、状态码、毫秒）；
2. 超过阈值的请求用 WARNING 级别单独标出来，不用翻全量日志找。
"""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.http.request_timing import RequestTimingMiddleware, logger as timing_logger


class _Capture(logging.Handler):
    """直接挂在中间件自己的 logger 上。

    不用 `caplog`：`uvicorn.error.*` 的 `propagate=False`（uvicorn 的 LOGGING_CONFIG
    这么配的），`caplog` 抓 root 传播抓不到它。
    """

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture()
def captured():
    handler = _Capture()
    previous = timing_logger.level
    timing_logger.addHandler(handler)
    timing_logger.setLevel(logging.INFO)
    try:
        yield handler.records
    finally:
        timing_logger.removeHandler(handler)
        timing_logger.setLevel(previous)


def _app(**options) -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestTimingMiddleware, **options)

    @app.get("/fast")
    async def fast() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/slow")
    async def slow() -> dict[str, bool]:
        import asyncio

        await asyncio.sleep(0.05)
        return {"ok": True}

    @app.get("/boom")
    async def boom() -> dict[str, bool]:
        raise RuntimeError("boom")

    return app


def test_every_request_logs_its_duration(captured):
    """每个请求一条 INFO，带方法、路径、状态码与毫秒。"""
    with TestClient(_app()) as client:
        assert client.get("/fast").status_code == 200

    records = captured
    assert records, "没有任何耗时日志"
    message = records[-1].getMessage()
    assert "GET" in message
    assert "/fast" in message
    assert "200" in message
    assert "ms" in message


def test_slow_requests_are_warned_not_just_logged(captured):
    """超过阈值的请求用 WARNING —— 不用翻全量日志找慢请求。"""
    with TestClient(_app(slow_ms=10)) as client:
        assert client.get("/slow").status_code == 200

    warnings = [r for r in captured if r.levelno >= logging.WARNING]
    assert warnings, "慢请求没有 WARNING"
    assert any("/slow" in r.getMessage() for r in warnings)


def test_a_failing_request_still_logs_its_duration(captured):
    """抛异常的请求也要记耗时 —— 否则「慢且失败」这一类完全看不见。"""
    with TestClient(_app(), raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500

    records = captured
    assert records, "失败的请求没有耗时日志"
    assert any("/boom" in r.getMessage() for r in records)


def test_the_middleware_does_not_swallow_the_response():
    """中间件只观察，不改写响应。"""
    with TestClient(_app()) as client:
        response = client.get("/fast")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
