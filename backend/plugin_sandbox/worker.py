"""The plugin-side worker: runs in its own process, speaks newline JSON on stdio.

Security: stdout is the protocol. Anything the plugin prints is redirected to stderr
before the plugin is imported, so a stray ``print`` can never corrupt a response.

The worker only receives what the host chooses to send (note content is included only
when the manifest asks for ``notes:read``), and it re-checks that permission before
handing content to a hook. OS confinement is the host's job; this file never assumes
it is trusted.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib
import json
import os
import sys
import traceback
from typing import Any

PROTOCOL = 1
MAX_BODY_BYTES = 2_000_000
HOOKS_WITH_CONTENT = frozenset({"on_note_create", "on_note_save", "on_note_load", "on_search"})


class HostBridge:
    """Synchronous plugin-to-host RPC over the same stdio protocol."""

    def __init__(self, stdin: Any, stdout: Any) -> None:
        self._stdin = stdin
        self._stdout = stdout
        self._next_id = 1

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        request_id = self._next_id
        self._next_id += 1
        self._stdout.write(json.dumps({
            "id": request_id,
            "method": "host_call",
            "params": {"name": name, "arguments": arguments},
        }, ensure_ascii=False) + "\n")
        self._stdout.flush()
        while True:
            line = self._stdin.readline()
            if not line:
                raise WorkerError("host_disconnected", "host closed the plugin connection")
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                raise WorkerError("invalid_host_response", "host sent non-JSON data") from exc
            if message.get("id") != request_id:
                continue
            if message.get("ok"):
                return message.get("result")
            error = message.get("error") or {}
            raise WorkerError(
                str(error.get("code") or "host_error"),
                str(error.get("message") or "host call failed"),
            )


class WorkerError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Runtime:
    def __init__(self) -> None:
        self.plugin: Any = None
        self.permissions: set[str] = set()
        self.package_dir = ""
        self.storage_dir = ""
        self.entry = ""
        self.stdin: Any = None
        self.stdout: Any = None
        self.routes: Any = None
        self.tools: dict[str, Any] = {}

    def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        package_dir = str(params.get("package_dir") or "")
        entry = str(params.get("entry") or "")
        permissions = params.get("permissions") or []
        storage_dir = str(params.get("storage_dir") or "")
        notes_dir = str(params.get("notes_dir") or "")
        config = params.get("config") or {}
        if not package_dir or not entry:
            raise WorkerError("invalid_initialize", "package_dir and entry are required")
        if not isinstance(permissions, list) or not all(isinstance(item, str) for item in permissions):
            raise WorkerError("invalid_initialize", "permissions must be a string list")
        if not isinstance(config, dict):
            raise WorkerError("invalid_initialize", "config must be an object")

        self.package_dir = package_dir
        self.storage_dir = storage_dir
        self.entry = entry
        self.permissions = set(permissions)
        sys.path.insert(0, package_dir)
        # The host creates storage before launch. AppContainer has no access
        # to its parents, so even a recursive makedirs(exist_ok=True) can fail.
        if storage_dir and not os.path.isdir(storage_dir):
            raise WorkerError("storage_unavailable", "无法打开插件自己的数据目录")

        module_name, _, class_name = entry.partition(":")
        module = importlib.import_module(module_name)
        plugin_class = getattr(module, class_name, None)
        if plugin_class is None:
            raise WorkerError("entry_missing", f"{entry} not found")
        self.plugin = plugin_class()

        context = type("PluginContext", (), {
            "host": HostBridge(self.stdin, self.stdout),
            "notes_dir": notes_dir,
            "plugins_dir": package_dir,
            "storage_dir": storage_dir,
            "config": dict(config),
            "logger": _StderrLogger("plugin"),
        })()
        self.plugin.host = context.host
        setup = getattr(self.plugin, "setup", None)
        if callable(setup):
            setup(context)

        get_tools = getattr(self.plugin, "get_tools", None)
        if callable(get_tools):
            declared = get_tools()
            if not isinstance(declared, dict) or not all(
                callable(handler) for handler in declared.values()
            ):
                raise WorkerError("invalid_tools", "get_tools() must return {name: callable}")
            self.tools = dict(declared)

        get_routes = getattr(self.plugin, "get_routes", None)
        if callable(get_routes):
            router = get_routes()
            if router is not None:
                try:
                    from fastapi import FastAPI
                except Exception as exc:  # pragma: no cover - app venv always ships fastapi
                    raise WorkerError("runtime_unavailable", f"fastapi missing: {exc}") from exc
                app = FastAPI()
                app.include_router(router)
                self.routes = app
        return {"protocol": PROTOCOL, "name": getattr(self.plugin, "name", ""),
                "version": getattr(self.plugin, "version", "")}

    def hook(self, params: dict[str, Any]) -> Any:
        name = str(params.get("name") or "")
        if not name.startswith("on_") or name not in {
            "on_app_startup", "on_app_shutdown", "on_note_create", "on_note_save",
            "on_note_load", "on_note_delete", "on_search", "on_chapter_audit",
        }:
            raise WorkerError("unknown_hook", f"unknown hook: {name}")
        if name in HOOKS_WITH_CONTENT and "notes:read" not in self.permissions:
            raise WorkerError("permission_denied", f"{name} requires notes:read")
        method = getattr(self.plugin, name, None)
        if not callable(method):
            return {"handled": False}
        args = {key: value for key, value in params.items() if key != "name"}
        if "results" in args and isinstance(args["results"], list):
            args["results"] = args["results"]
        returned = method(**args)
        if name in {"on_note_create", "on_note_save", "on_note_load", "on_search"}:
            if returned is not None and not isinstance(returned, (str, list)):
                raise WorkerError("invalid_return", f"{name} returned a non-string/list value")
            if name in {"on_note_create", "on_note_save"} and returned is not None and "notes:write" not in self.permissions:
                return {"handled": False, "ignored": "notes:write not granted"}
        return {"handled": True, "result": returned}

    def tool(self, params: dict[str, Any]) -> Any:
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if name not in self.tools:
            raise WorkerError("unknown_tool", f"unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise WorkerError("invalid_arguments", "tool arguments must be an object")
        result = self.tools[name](arguments)
        try:
            json.dumps(result, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise WorkerError("invalid_result", f"tool {name} returned non-JSON data") from exc
        return result

    def route(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.routes is None:
            raise WorkerError("route_missing", "plugin exposes no routes")
        method = str(params.get("method") or "GET").upper()
        path = str(params.get("path") or "/")
        if not path.startswith("/"):
            path = "/" + path
        body = base64.b64decode(params.get("body") or "")
        if len(body) > MAX_BODY_BYTES:
            raise WorkerError("body_too_large", "request body too large")
        headers = [
            (str(key).lower().encode("latin-1"), str(value).encode("latin-1"))
            for key, value in (params.get("headers") or {}).items()
        ]
        query = str(params.get("query") or "").encode("latin-1")
        sent: list[dict[str, Any]] = []

        async def call() -> dict[str, Any]:
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("latin-1"),
                "query_string": query,
                "headers": headers,
                "client": ("127.0.0.1", 0),
                "server": ("plugin", 0),
                "root_path": "",
            }
            delivered = False

            async def receive() -> dict[str, Any]:
                nonlocal delivered
                if delivered:
                    return {"type": "http.disconnect"}
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}

            async def send(message: dict[str, Any]) -> None:
                sent.append(message)

            await self.routes(scope, receive, send)
            status = 500
            response_headers: dict[str, str] = {}
            chunks: list[bytes] = []
            for message in sent:
                if message["type"] == "http.response.start":
                    status = int(message.get("status", 500))
                    for key, value in message.get("headers", []):
                        response_headers[key.decode("latin-1")] = value.decode("latin-1")
                elif message["type"] == "http.response.body":
                    chunks.append(message.get("body", b""))
            return {
                "status": status,
                "headers": response_headers,
                "body": base64.b64encode(b"".join(chunks)).decode("ascii"),
            }

        return asyncio.run(call())


class _StderrLogger:
    def __init__(self, prefix: str):
        self.prefix = prefix

    def _write(self, level: str, message: str) -> None:
        print(f"[{self.prefix}] {level}: {message}", file=sys.stderr, flush=True)

    def info(self, message: str, *args: Any) -> None:
        self._write("INFO", message % args if args else message)

    def warning(self, message: str, *args: Any) -> None:
        self._write("WARN", message % args if args else message)

    warn = warning

    def error(self, message: str, *args: Any) -> None:
        self._write("ERROR", message % args if args else message)

    def exception(self, message: str, *args: Any) -> None:
        self._write("ERROR", message % args if args else message)
        traceback.print_exc(file=sys.stderr)


def serve(runtime: Runtime, stdin, stdout) -> int:
    runtime.stdin = stdin
    runtime.stdout = stdout
    for raw in stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            _send(stdout, None, error=("invalid_json", "request is not JSON"))
            continue
        request_id = request.get("id")
        method = request.get("method")
        params = request.get("params") or {}
        try:
            if method == "initialize":
                result = runtime.initialize(params)
            elif method == "hook":
                result = runtime.hook(params)
            elif method == "tool":
                result = runtime.tool(params)
            elif method == "route":
                result = runtime.route(params)
            elif method == "shutdown":
                _send(stdout, request_id, result={"stopped": True})
                return 0
            else:
                raise WorkerError("unknown_method", f"unknown method: {method}")
            _send(stdout, request_id, result=result)
        except WorkerError as exc:
            _send(stdout, request_id, error=(exc.code, str(exc)))
        except Exception as exc:  # a plugin bug must not kill the protocol loop
            traceback.print_exc(file=sys.stderr)
            _send(stdout, request_id, error=("plugin_error", f"{type(exc).__name__}: {exc}"))
    return 0


def _send(stdout, request_id, *, result: Any = None, error: tuple[str, str] | None = None) -> None:
    message = {"id": request_id}
    if error is not None:
        message["ok"] = False
        message["error"] = {"code": error[0], "message": error[1]}
    else:
        message["ok"] = True
        message["result"] = result
    stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True)
    parser.add_argument("--storage", default="")
    parser.add_argument("--site", action="append", default=[])
    args = parser.parse_args(argv)

    # Keep the protocol on a private handle; redirect fd 1 so plugin prints go to stderr.
    protocol_out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    os.chdir(args.package)
    for site in reversed(args.site):
        if site:
            sys.path.insert(0, site)
    runtime = Runtime()
    runtime.storage_dir = args.storage
    return serve(runtime, sys.stdin, protocol_out)


if __name__ == "__main__":
    raise SystemExit(main())
