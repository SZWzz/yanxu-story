"""请求耗时日志（2026-11-23 后端审计 P2-1）。

审计发现：中间件只有 CORS / GZip / Session / RuntimeBinding。uvicorn 默认 access log
只记状态码，**不记耗时** —— 线上变慢时无法定位是哪个端点。

这里补一条纯观察的中间件：每个请求记一条 INFO（方法、路径、状态码、毫秒），
超过阈值的用 WARNING 单独标出来，不用翻全量日志找慢请求。

**刻意不做的事**：
- 不改写响应、不加响应头（那是另一件事，且会让缓存/代理行为变复杂）；
- 不采样（本地单用户应用，请求量小，全量记才有用）；
- 不记请求体（可能含作者正文）。
"""

from __future__ import annotations

import logging
import time
from typing import Any

# 挂在 `uvicorn.error` 下：uvicorn 的 LOGGING_CONFIG 只给 `uvicorn.*` 配 handler，
# root logger 没有 handler —— 用 `backend.*` 的 logger 会被静默丢弃（实测：请求到了、
# 日志一条没有）。`uvicorn.error` 有 handler 且 propagate=False，正好接住。
logger = logging.getLogger("uvicorn.error.request_timing")

#: 超过这个毫秒数就用 WARNING。本地 SQLite 读接口实测 3–35ms，写接口偶发 200ms+，
#: 所以 500ms 是「真的慢了」而不是「正常抖动」。
DEFAULT_SLOW_MS = 500.0


class RequestTimingMiddleware:
    """给每个 ASGI 请求记一条耗时日志。"""

    def __init__(self, app: Any, *, slow_ms: float = DEFAULT_SLOW_MS) -> None:
        self.app = app
        self.slow_ms = float(slow_ms)

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", ""))
        path = str(scope.get("path", ""))
        status_code = 0

        async def send_wrapper(message) -> None:
            nonlocal status_code
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 0))
            await send(message)

        started = time.perf_counter()
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # 抛异常的请求也要记：否则「慢且失败」这一类完全看不见。
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            level = logging.WARNING if elapsed_ms >= self.slow_ms else logging.INFO
            logger.log(
                level,
                "%s %s -> %s in %.1fms",
                method,
                path,
                status_code or "error",
                elapsed_ms,
            )
