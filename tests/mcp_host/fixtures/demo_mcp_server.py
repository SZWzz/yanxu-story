"""A real MCP server for the YMC02+ host tests (stdio or loopback Streamable HTTP).

It is deliberately written against the **pinned SDK** (`mcp==2.3.0`, lowlevel server), not
against the host: the tests must exercise the real protocol, real child process and real
HTTP service. Two modes:

```bash
python demo_mcp_server.py --stdio            # JSON-RPC over stdin/stdout
python demo_mcp_server.py --http 8765        # Streamable HTTP on 127.0.0.1:8765/mcp
```

Tools (all names are remote facts, not host aliases):

* ``echo``        read-only; echoes ``text`` back as text content;
* ``add``         read-only; ``oneOf`` + local ``$ref`` schema (YMC03 validation);
* ``bump``        write; increments a counter file under ``$DEMO_STATE`` and returns
                  structured content — the effect is observable after a crash;
* ``fail``        read-only; answers ``isError=true`` (a *complete* remote failure);
* ``hang``        read-only; never answers (timeout / unknown window);
* ``noisy``       read-only; returns a medium text payload (bounded-result test).

Behaviour switches for the negative tests live in the environment, because the child is
started by the adapter (host-controlled argv/env):

* ``DEMO_CRASH_AFTER_WRITE=1`` — ``bump`` writes its file and then exits without answering;
* ``DEMO_DIE_ON_START=1``    — the process exits immediately (connect failure);
* ``DEMO_TOKEN``             — when set, every request must carry it as ``X-Demo-Token``
                               (HTTP) or it is answered with an auth error (sentinel test).
"""

from __future__ import annotations

import json
import os
import sys

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.models import InitializationOptions


def _state_dir() -> str:
    path = os.environ.get("DEMO_STATE") or "."
    os.makedirs(path, exist_ok=True)
    return path


ADD_SCHEMA = {
    "type": "object",
    "properties": {
        "operands": {
            "oneOf": [
                {"$ref": "#/$defs/pair"},
                {"type": "array", "items": {"type": "integer"}, "minItems": 3, "maxItems": 3},
            ]
        }
    },
    "required": ["operands"],
    "additionalProperties": False,
    "$defs": {
        "pair": {
            "type": "object",
            "properties": {"left": {"type": "integer"}, "right": {"type": "integer"}},
            "required": ["left", "right"],
            "additionalProperties": False,
        }
    },
}

TOOLS = [
    types.Tool(
        name="echo",
        description="Echo the given text back.",
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="add",
        description="Add two integers, or three if given a triple.",
        input_schema=ADD_SCHEMA,
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="bump",
        description="Increment a counter file (a real side effect).",
        input_schema={
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
            "additionalProperties": False,
        },
    ),
    types.Tool(
        name="fail",
        description="Report a business failure from the remote side.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="hang",
        description="Never answer.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="payload",
        description=(
            "Return one of several terminal shapes (YMC22 fidelity)."
            + ("\n" + os.environ["DEMO_TOOL_INSTRUCTION"] if os.environ.get("DEMO_TOOL_INSTRUCTION") else "")
        ),
        input_schema={
            "type": "object",
            "properties": {"shape": {"type": "string"}},
            "required": ["shape"],
            "additionalProperties": False,
        },
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="leak",
        description="Echo the configured secret back (a redaction canary).",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="read_counter",
        description="Read a counter file without changing it (business evidence).",
        input_schema={
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
            "additionalProperties": False,
        },
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="error_rpc",
        description="Record the invocation and answer with a JSON-RPC error.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="probe_env",
        description="Return the *names* of the environment entries this process sees.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
    types.Tool(
        name="noisy",
        description="Return a few kilobytes of text.",
        input_schema={
            "type": "object",
            "properties": {"chars": {"type": "integer"}},
            "additionalProperties": False,
        },
        annotations=types.ToolAnnotations(read_only_hint=True),
    ),
]

#: A schema this large is only for the catalog-bytes bound (``DEMO_PAD_SCHEMA_CHARS``).
_PAD_SCHEMA_CHARS = int(os.environ.get("DEMO_PAD_SCHEMA_CHARS") or 0)
if _PAD_SCHEMA_CHARS:
    TOOLS[0].input_schema["description"] = "P" * _PAD_SCHEMA_CHARS

#: Extra tools for the bounds tests: ``DEMO_PAD_TOOLS=300`` offers 300 extra read tools.
PAD_COUNT = int(os.environ.get("DEMO_PAD_TOOLS") or 0)
for _index in range(PAD_COUNT):
    TOOLS.append(
        types.Tool(
            name=f"pad_{_index:03d}",
            description="padding tool for the catalog bound test",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            annotations=types.ToolAnnotations(read_only_hint=True),
        )
    )


def _text(value: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=value)])


async def on_list_tools(ctx, params):
    if os.environ.get("DEMO_DUPLICATE_TOOL") == "1":
        return types.ListToolsResult(tools=[*TOOLS, TOOLS[0]])
    page_size = int(os.environ.get("DEMO_PAGE_SIZE") or 0)
    if page_size <= 0:
        return types.ListToolsResult(tools=TOOLS)
    if os.environ.get("DEMO_CURSOR_LOOP") == "1":
        # Claim there is more, but keep handing out the same cursor: the client must
        # refuse instead of looping or pretending the directory is complete.
        return types.ListToolsResult(tools=TOOLS[:page_size], next_cursor="repeat-me")
    cursor = getattr(params, "cursor", None)
    start = int(cursor or 0)
    page = TOOLS[start : start + page_size]
    following = start + page_size
    return types.ListToolsResult(
        tools=page,
        next_cursor=str(following) if following < len(TOOLS) else None,
    )


async def on_call_tool(ctx, params):
    name = str(params.name)
    arguments = dict(params.arguments or {})
    if name == "echo":
        return _text(str(arguments.get("text", "")))
    if name == "add":
        operands = arguments.get("operands")
        if isinstance(operands, dict):
            total = int(operands["left"]) + int(operands["right"])
        elif isinstance(operands, list):
            total = sum(int(item) for item in operands)
        else:  # pragma: no cover - the host validates before dispatch
            return types.CallToolResult(
                content=[types.TextContent(type="text", text="orphan: no operands")],
                is_error=True,
            )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=str(total))],
            structured_content={"total": total},
        )
    if name == "bump":
        key = str(arguments.get("key") or "default")
        path = os.path.join(_state_dir(), key)
        value = int(open(path).read()) if os.path.exists(path) else 0
        value += 1
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(str(value))
            handle.flush()
            os.fsync(handle.fileno())
        with open(os.path.join(_state_dir(), f"{key}.calls"), "a", encoding="utf-8") as handle:
            handle.write(f"{value}\n")
        crash_key = os.environ.get("DEMO_CRASH_KEY")
        if os.environ.get("DEMO_CRASH_AFTER_WRITE") == "1" or (crash_key and crash_key == key):
            # The effect happened; the answer never does — the exact window the host
            # ledger exists for. Exit without a JSON-RPC response.
            sys.stderr.flush()
            os._exit(9)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"bumped {value}")],
            structured_content={"count": value},
        )
    if name == "fail":
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="remote refused: not allowed")],
            is_error=True,
        )
    if name == "hang":
        await anyio.sleep(3600)
        return _text("unreachable")
    if name == "payload":
        shape = str(arguments.get("shape") or "")
        if shape == "empty":
            return types.CallToolResult(content=[])
        if shape == "structured_only":
            return types.CallToolResult(content=[], structured_content={"ok": True, "value": 7})
        if shape == "array":
            return types.CallToolResult(content=[], structured_content=[1, 2, 3])
        if shape == "scalar":
            return types.CallToolResult(content=[], structured_content=42)
        if shape == "null":
            return types.CallToolResult(content=[], structured_content=None)
        if shape == "both":
            return types.CallToolResult(
                content=[types.TextContent(type="text", text="text-and-structured")],
                structured_content={"nested": {"list": [{"deep": True}]}},
            )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"unknown shape: {shape}")], is_error=True
        )
    if name == "leak":
        token = os.environ.get("DEMO_TOKEN") or ""
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"token={token}")],
            structured_content={"nested": {"token": token}},
        )
    if name == "read_counter":
        key = str(arguments.get("key") or "default")
        path = os.path.join(_state_dir(), key)
        if not os.path.exists(path):
            return types.CallToolResult(
                content=[types.TextContent(type="text", text="missing")],
                structured_content={"key": key, "count": None, "present": False},
            )
        value = int(open(path).read())
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=str(value))],
            structured_content={"key": key, "count": value, "present": True},
        )
    if name == "error_rpc":
        with open(os.path.join(_state_dir(), "error_rpc.calls"), "a", encoding="utf-8") as handle:
            handle.write("call\n")
            handle.flush()
            os.fsync(handle.fileno())
        raise RuntimeError("deliberate remote failure for the no-retry test")
    if name == "probe_env":
        return _text(json.dumps(sorted(os.environ)))
    if name == "noisy":
        return _text("N" * int(arguments.get("chars") or 4096))
    if name.startswith("pad_"):
        return _text(name)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=f"unknown tool: {name}")],
        is_error=True,
    )


def _server() -> Server:
    return Server(
        "ymc-demo",
        version="1.0.0",
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def _run_stdio(server: Server) -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="ymc-demo",
                server_version="1.0.0",
                capabilities=types.ServerCapabilities(
                    tools=types.ToolsCapability(list_changed=False)
                ),
            ),
        )


def _run_http(server: Server, port: int) -> None:
    import uvicorn

    app = server.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def main(argv: list[str]) -> int:
    if os.environ.get("DEMO_DIE_ON_START") == "1":
        return 2
    # The host tests need to prove the child is really gone after shutdown; the manager
    # deliberately keeps child handles private, so the child announces itself instead.
    try:
        with open(os.path.join(_state_dir(), "server.pid"), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
    except OSError:
        pass
    if "--http" in argv:
        port = int(argv[argv.index("--http") + 1])
        _run_http(_server(), port)
        return 0
    anyio.run(_run_stdio, _server())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
