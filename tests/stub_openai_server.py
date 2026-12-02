"""A local, spec-shaped OpenAI chat-completions endpoint for the Agent canary.

This exists to answer one question nothing else in the suite can: does StoryIDE's
*production* Agent path — `submit_message` → harness → pydantic-ai OpenAI provider →
staged artifact — actually work end to end? `agent_harness.py:432` refuses `fake`/`test`
providers in the served app, and that boundary is not opened for tests, so the only way
through the real code is an endpoint that speaks the real wire format.

It is a protocol stub, not a model: the reply is fixed text supplied by the caller. It
proves the plumbing (request shape, streaming, tool-call round trip, artifact staging,
apply) and proves nothing about creative quality — which is exactly the distinction the
0.4.0 plan draws for the real-provider record.

Run standalone:  python tests/stub_openai_server.py --port 4599 --text "…"
Use in a test:   with StubProvider(text="…") as base_url: …
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

__all__ = ["StubProvider", "requests_seen"]

REQUESTS: list[dict[str, Any]] = []


class _Handler(BaseHTTPRequestHandler):
    server: "_StubServer"  # type: ignore[assignment]

    def log_message(self, *args: Any) -> None:  # silence the default stderr spam
        return

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path.endswith("/__test__/requests"):
            self._json({"requests": [entry["body"] for entry in REQUESTS]})
            return
        if self.path.endswith("/models"):
            payload = {"object": "list", "data": [{"id": self.server.model_id, "object": "model"}]}
            self._json(payload)
            return
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_error(400, "stub: request body is not JSON")
            return
        REQUESTS.append(
            {
                "path": self.path,
                "body": body,
                "at": time.time(),
                # 凭据在不在请求头里，是「引擎有没有把 provider 配置丢掉」的唯一可见证据。
                # 小写键：测试里比较的是 `authorization`，别让 HTTP 头的大小写写死断言。
                "headers": {str(key).lower(): str(value) for key, value in self.headers.items()},
            }
        )
        if self.server.delay_seconds:
            # A run that answers instantly makes "author edits while the Agent is working"
            # untestable: there is no window. The delay is the only thing this stub fakes
            # about *time*, and it is the same kind of knob the TTL already is.
            time.sleep(self.server.delay_seconds)
        if not self.path.endswith("/chat/completions"):
            self.send_error(404, f"stub: no route for {self.path}")
            return

        tool_calls = self.server.next_tool_calls(body)
        if tool_calls is not None:
            if body.get("stream", False):
                self._complete(tool_calls=tool_calls)
            else:
                self._complete_json(tool_calls=tool_calls)
            return
        reply = self.server.reply_for(body)
        if body.get("stream", False):
            self._complete(text=reply)
        else:
            self._complete_json(text=reply)

    def _complete_json(
        self,
        text: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> None:
        message: dict[str, Any] = {"role": "assistant", "content": text if tool_calls is None else None}
        if tool_calls is not None:
            message["tool_calls"] = [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {
                        "name": call["function"]["name"],
                        "arguments": json.dumps(call["function"]["arguments"], ensure_ascii=False),
                    },
                }
                for call in tool_calls
            ]
        payload = {
            "id": "chatcmpl-stub",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": self.server.model_id,
            "choices": [{
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if tool_calls is not None else "stop",
            }],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
        }
        self._json(payload)

    def _complete(self, text: str | None = None, tool_calls: list[dict[str, Any]] | None = None) -> None:
        model = self.server.model_id
        created = int(time.time())

        def chunk(delta: dict[str, Any], finish: str | None = None) -> bytes:
            payload = {
                "id": "chatcmpl-stub",
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")

        abort = getattr(self.server, "abort_after_bytes", None)
        stream_frames = bool(getattr(self.server, "stream_frames", False)) and abort is None

        def pieces():
            yield chunk({"role": "assistant", "content": ""})
            if tool_calls:
                for index, call in enumerate(tool_calls):
                    yield chunk(
                        {
                            "tool_calls": [
                                {
                                    "index": index,
                                    "id": call["id"],
                                    "type": "function",
                                    "function": {
                                        "name": call["function"]["name"],
                                        "arguments": json.dumps(call["function"]["arguments"], ensure_ascii=False),
                                    },
                                }
                            ]
                        }
                    )
                yield chunk({}, "tool_calls")
            else:
                answer = text or ""
                size = getattr(self.server, "chunk_size", 24)
                for start in range(0, len(answer), size):
                    yield chunk({"content": answer[start : start + size]})
                yield chunk({}, "stop")
            yield (
                b"data: "
                + json.dumps(
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model,
                        "choices": [],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                    }
                ).encode("utf-8")
                + b"\n\n"
            )
            yield b"data: [DONE]\n\n"

        if stream_frames:
            # P06 needs the first provider frame to arrive before the rest of a long
            # answer is serialized. Otherwise local fixture work is misreported as
            # time-to-first-token. Default test mode retains its single-write shape.
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("cache-control", "no-cache")
            self.send_header("connection", "close")
            self.end_headers()
            for piece in pieces():
                self.wfile.write(piece)
                self.wfile.flush()
            self.close_connection = True
            return

        materialized = list(pieces())
        stream = b"".join(materialized)

        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.send_header("content-length", str(len(stream)))
        self.end_headers()
        if abort is None:
            self.wfile.write(stream)
            return
        # 按**整帧**边界截：半行 JSON 会先撞进解码错误，测出来的是解析行为而不是
        # 「连接断了」。断掉之后必须关掉连接，让客户端看见的就是承诺过 N 字节却只收到 M 字节。
        sent = 0
        for piece in materialized:
            if sent + len(piece) > abort or sent >= abort:
                break
            sent += len(piece)
        if sent == 0:
            # 一帧都发不出去就等于「响应之前失败」，那是显式失败不是 unknown —— 宁可多给一帧。
            sent = len(pieces[0])
        self.wfile.write(stream[:sent])
        self.wfile.flush()
        self.close_connection = True

    def _json(self, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        text: str,
        model_id: str,
        tool_plan: list[dict[str, Any]],
        delay_seconds: float = 0.0,
    ):
        super().__init__(address, _Handler)
        self.text = text
        self.model_id = model_id
        self.tool_plan = list(tool_plan)
        self.delay_seconds = delay_seconds
        self.calls = 0

    def reply_for(self, body: dict[str, Any]) -> str:
        # The turn's own words decide the answer, so a test can assert the prompt really
        # reached the endpoint rather than a canned string arriving regardless.
        if self.calls == 0 and "{{prompt}}" in self.text:
            messages = body.get("messages") or []
            last = next((m for m in reversed(messages) if m.get("role") == "user"), {})
            return self.text.replace("{{prompt}}", str(last.get("content") or ""))
        return self.text

    def next_tool_calls(self, body: dict[str, Any]) -> list[dict[str, Any]] | None:
        """这一笔要回的工具调用；`None` = 回正文。

        计划文件里的一格是「这一次请求的动作列表」：`[{...}]` 回工具调用、`null` 回正文。
        **`[]` 不等于正文** —— 它表示「这一笔确实回了工具调用，只是清单是空的」（finish_reason
        是 `tool_calls`），真实客户端会把它读成「模型没说任何话」。要正文就写 `null`。
        """

        step = self.tool_plan[self.calls] if self.calls < len(self.tool_plan) else None
        self.calls += 1
        return step


class StubProvider:
    """Context manager that runs the stub and yields its `base_url`."""

    def __init__(
        self,
        text: str = "夜色压下来，灯塔还在转。",
        model_id: str = "stub-writer",
        tool_plan: list[dict[str, Any]] | None = None,
        delay_seconds: float = 0.0,
        chunk_size: int = 24,
        port: int = 0,
        abort_after_bytes: int | None = None,
        stream_frames: bool = False,
    ):
        # port=0 让内核挑端口（既有全部调用方的行为）；只有「跨运行必须沿用同一个 provider 线」
        # 的量具（p10_legacy_vault_proof）才显式钉一个端口 —— 换 URL 会被配置漂移守卫正确地拒掉。
        self.server = _StubServer(("127.0.0.1", port), text, model_id, tool_plan or [], delay_seconds)
        # 帧数 = 性能指标的分母，所以它必须是显式可控的，而不是「24 字符一片」这个实现巧合。
        # 默认值保持 24，既有 T20/P01 用例的形状不变。
        self.server.chunk_size = max(1, int(chunk_size))
        # 「Provider 半路消失」是 unknown 终态那一格的输入：headers 里 content-length 已按完整流
        # 报出，正文写到第 N 字节就把连接断掉。没有这个旋钮，量具只能测「响应之前失败」，
        # 那一类是显式失败不是 unknown —— 副作用是否已发生无从判断才是 unknown 的定义。
        self.server.abort_after_bytes = None if abort_after_bytes is None else max(1, int(abort_after_bytes))
        self.server.stream_frames = bool(stream_frames)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        port = self.server.server_address[1]
        return f"http://127.0.0.1:{port}/v1"

    def __enter__(self) -> "StubProvider":
        REQUESTS.clear()
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def requests_seen() -> list[dict[str, Any]]:
    return list(REQUESTS)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=4599)
    parser.add_argument("--text", default="夜色压下来，灯塔还在转。")
    parser.add_argument("--model", default="stub-writer")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds to hold the request open")
    parser.add_argument(
        "--tool-plan-file",
        help="JSON: 每请求一笔的工具调用计划 [[{id, function:{name, arguments}}], ...]，用完之后回正文",
    )
    args = parser.parse_args()
    plan: list[list[dict[str, Any]]] = []
    if args.tool_plan_file:
        raw = json.loads(Path(args.tool_plan_file).read_text(encoding="utf-8"))
        # 形状错了要在起来之前说清楚：计划是按请求索引的一层列表，写成裸的一层调用列表
        # 会让第一笔请求把 dict 当 list 迭代，症状是「桩回了半帧垃圾」而不是「参数错了」。
        # 一格可以是 `null`（这一笔回正文），其余必须是调用列表。
        if not isinstance(raw, list) or any(
            step is not None and not isinstance(step, list) for step in raw
        ):
            raise SystemExit("--tool-plan-file 必须是「每请求一笔」的列表的列表（或 null 表示回正文）")
        plan = raw
    server = _StubServer(("127.0.0.1", args.port), args.text, args.model, plan, args.delay)
    print(f"stub OpenAI endpoint on http://127.0.0.1:{args.port}/v1 (model {args.model})")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
