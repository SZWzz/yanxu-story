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
from typing import Any

__all__ = ["StubProvider", "requests_seen"]

REQUESTS: list[dict[str, Any]] = []


class _Handler(BaseHTTPRequestHandler):
    server: "_StubServer"  # type: ignore[assignment]

    def log_message(self, *args: Any) -> None:  # silence the default stderr spam
        return

    def do_GET(self) -> None:  # noqa: N802 - http.server API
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
        REQUESTS.append({"path": self.path, "body": body, "at": time.time()})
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
            self._complete(tool_calls=tool_calls)
            return
        self._complete(text=self.server.reply_for(body))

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

        pieces: list[bytes] = [chunk({"role": "assistant", "content": ""})]
        if tool_calls:
            for index, call in enumerate(tool_calls):
                pieces.append(
                    chunk(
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
                )
            pieces.append(chunk({}, "tool_calls"))
        else:
            answer = text or ""
            for start in range(0, len(answer), 24):
                pieces.append(chunk({"content": answer[start : start + 24]}))
            pieces.append(chunk({}, "stop"))
        pieces.append(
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
        pieces.append(b"data: [DONE]\n\n")
        stream = b"".join(pieces)

        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.send_header("content-length", str(len(stream)))
        self.end_headers()
        self.wfile.write(stream)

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
        plan = self.tool_plan[self.calls] if self.calls < len(self.tool_plan) else None
        self.calls += 1
        return plan


class StubProvider:
    """Context manager that runs the stub and yields its `base_url`."""

    def __init__(
        self,
        text: str = "夜色压下来，灯塔还在转。",
        model_id: str = "stub-writer",
        tool_plan: list[dict[str, Any]] | None = None,
        delay_seconds: float = 0.0,
    ):
        self.server = _StubServer(("127.0.0.1", 0), text, model_id, tool_plan or [], delay_seconds)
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
    args = parser.parse_args()
    server = _StubServer(("127.0.0.1", args.port), args.text, args.model, [], args.delay)
    print(f"stub OpenAI endpoint on http://127.0.0.1:{args.port}/v1 (model {args.model})")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
