"""P06 的 wire fixture：一个可注入故障的 OpenAI 形状 SSE 端点。

为什么不用 `tests/stub_openai_server.py`：那个桩把整段 SSE 一次性 `wfile.write()` 写完，
测不了 P06 真正要钉的东西 —— 拆包边界、中途断流、首帧之前失败、逐帧慢发。这里每一帧
都是单独一次 write+flush，故障（非 200、垃圾字节、中途关连接、悬挂到超时）也按脚本执行。

它是测试工装，不是 provider：回复内容全部由用例给定的帧序列决定。真 Provider 的可用性
按计划 §8 第 4 条另出报告，不用这里顶替。
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

__all__ = ["WireFixture", "frame", "done_frame", "delta", "requests_of", "frames_written"]

REQUESTS: list[dict[str, Any]] = []
WRITES: list[int] = []  # 每个流式响应实际写出去了几帧


def delta(
    *,
    content: str | None = None,
    reasoning: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    finish_reason: str | None = None,
    usage: dict[str, Any] | None = None,
) -> str:
    """一条 chat-completions SSE 帧（`data:` 行内容）。"""
    choice: dict[str, Any] = {"index": 0, "delta": {}, "finish_reason": finish_reason}
    patch: dict[str, Any] = {}
    if content is not None:
        patch["content"] = content
    if reasoning is not None:
        patch["reasoning_content"] = reasoning
    if tool_calls is not None:
        patch["tool_calls"] = tool_calls
    if patch:
        choice["delta"] = patch
    payload: dict[str, Any] = {
        "id": "chatcmpl-fixture",
        "object": "chat.completion.chunk",
        "created": 1_700_000_000,
        "model": "fixture-model",
        "choices": [choice],
    }
    if usage is not None:
        payload["usage"] = usage
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def frame(raw: str) -> str:
    return raw


def done_frame() -> str:
    return "data: [DONE]\n\n"


def requests_of(path_tail: str | None = None) -> list[dict[str, Any]]:
    if path_tail is None:
        return list(REQUESTS)
    return [r for r in REQUESTS if r["path"].endswith(path_tail)]


class _Handler(BaseHTTPRequestHandler):
    server: "_FixtureServer"  # type: ignore[assignment]

    def log_message(self, *args: Any) -> None:
        return

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("content-length") or 0)
        raw_body = self.rfile.read(length) or b"{}"
        try:
            body = json.loads(raw_body)
        except json.JSONDecodeError:
            body = {"_unparseable": raw_body[:200].decode("utf-8", "replace")}
        REQUESTS.append(
            {
                "path": self.path,
                "body": body,
                "raw": raw_body,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "at": time.time(),
            }
        )
        plan = self.server.next_plan()
        if plan is None:
            self.send_error(500, "fixture: no scripted plan left")
            return
        WRITES.append(0)
        self._execute(plan)

    def _execute(self, plan: dict[str, Any]) -> None:
        kind = plan.get("kind")
        if kind == "status":
            payload = json.dumps(plan.get("body") or {"error": {"message": plan.get("message", "boom")}},
                                     ensure_ascii=False).encode("utf-8")
            self.send_response(plan["code"])
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if kind == "hang":
            time.sleep(plan.get("seconds", 5.0))
            return
        if kind == "no_route":
            self.send_error(404, "fixture: no route")
            return

        # 流式响应：逐帧 write + flush，帧之间可插入延时与中断。
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.end_headers()
        for index, item in enumerate(plan.get("frames") or []):
            if isinstance(item, dict) and item.get("kill_after") == index:
                # 半帧然后关连接：真 provider 掐线时就是这样，连结束帧都没有。
                self.wfile.write(item.get("partial", "").encode("utf-8"))
                self.wfile.flush()
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            if isinstance(item, dict) and item.get("sleep_before"):
                time.sleep(float(item["sleep_before"]))
                continue
            text = item if isinstance(item, str) else item.get("raw", "")
            try:
                self.wfile.write(text.encode("utf-8"))
                self.wfile.flush()
                WRITES[-1] += 1
            except (BrokenPipeError, ConnectionResetError):
                return
        if plan.get("close_without_done"):
            self.close_connection = True
            return


class _FixtureServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, plans: list[dict[str, Any]]) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self._plans = list(plans)
        self._lock = threading.Lock()

    def next_plan(self) -> dict[str, Any] | None:
        with self._lock:
            return self._plans.pop(0) if self._plans else None


class WireFixture:
    """`with WireFixture([{"kind":"stream","frames":[...]}]) as fx:` —— 每次请求消费一段脚本。"""

    def __init__(self, plans: list[dict[str, Any]]) -> None:
        self.server = _FixtureServer(plans)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        port = self.server.server_address[1]
        return f"http://127.0.0.1:{port}/v1"

    def __enter__(self) -> "WireFixture":
        REQUESTS.clear()
        WRITES.clear()
        self.thread.start()
        return self

    def frames_written(self) -> int:
        """最后一个流式响应实际写出去几帧：取消是否真的让读侧收手，只有服务端数得清。"""
        return WRITES[-1] if WRITES else 0

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def stream_plan(*frames: str, **kwargs: Any) -> dict[str, Any]:
    plan: dict[str, Any] = {"kind": "stream", "frames": list(frames)}
    plan.update(kwargs)
    return plan
