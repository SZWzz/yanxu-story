"""YMC02：宿主侧 MCP 连接/目录 owner（`backend/agent_runtime/mcp_runtime.py`）。

这里用的都是**真的**：真的 stdio 子进程、真的 loopback Streamable HTTP 服务、真的
pinned SDK。锁的是计划 §4.4 的生命周期合同：

* 连接在同 event loop 上创建/关闭；跨 loop 交接活连接直接拒绝；
* 目录是一次有界读，发现**不执行业务工具**（`bump` 的效果文件必须不存在）；
* 两种协议 × 两种传输都真的能 discover + call；
* 目录超限/连接失败是显式失败（不是空目录、不是 ready）；
* 关闭后子进程真的没了，重复启动能重新构建。
"""

from __future__ import annotations

import asyncio
import gc
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from child_process import child_interpreter, child_is_alive  # noqa: E402
from backend import mcp_settings
from backend.agent_runtime import mcp_runtime
from backend.agent_runtime.mcp_runtime import McpRuntime, McpRuntimeError

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER = str(REPO_ROOT / "tests" / "mcp_host" / "fixtures" / "demo_mcp_server.py")


def _record(server_id: str = "demo", **overrides):
    payload = {
        "server_id": server_id,
        "display_name": server_id,
        "transport": "stdio",
        "protocol": "2025-11-25",
        "command": child_interpreter(),
        "args": [SERVER, "--stdio"],
        "cwd": str(REPO_ROOT),
        "env": {"DEMO_STATE": overrides.pop("state_dir")},
    }
    payload.update(overrides)
    return mcp_settings.create_server(payload)


def _free_port() -> int:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _start_http_server(state_dir: Path, env_extra: dict[str, str] | None = None):
    port = _free_port()
    process = subprocess.Popen(
        [child_interpreter(), SERVER, "--http", str(port)],
        env={**os.environ, "DEMO_STATE": str(state_dir), **(env_extra or {})},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 0.1).close()
            return process, port
        except OSError:
            if process.poll() is not None:
                break
            time.sleep(0.05)
    process.kill()
    raise AssertionError("the demo MCP HTTP server did not start")


def _run(coro_factory, runtime: McpRuntime | None = None):
    async def wrapped():
        rt = runtime or McpRuntime()
        try:
            return await coro_factory(rt)
        finally:
            await rt.close()
            # Finalize loop-bound leftovers (transport streams, futures) while this loop
            # is still the running one: otherwise a later test's loop close surfaces as a
            # stray "Event loop is closed" unraisable that looks like a product leak.
            gc.collect()
            await asyncio.sleep(0)

    return asyncio.run(wrapped())


def test_stdio_discovery_reads_the_real_directory_without_running_a_business_tool(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))

    async def scenario(runtime: McpRuntime):
        return await runtime.discover("demo", authorization_scope="test")

    result = _run(scenario)

    names = [tool["name"] for tool in result.tools]
    assert names == ["echo", "add", "bump", "fail", "hang", "payload", "leak", "read_counter", "error_rpc", "probe_env", "noisy"]
    assert result.complete is True
    assert result.pages_read >= 1
    assert not (state / "bump").exists(), "discovery listed the directory and also ran a write tool"
    assert not (state / "bump.calls").exists()
    # Hints are data, never authority; the DTO may carry them but the entry has no effects.
    assert result.tools[0]["annotations"].get("readOnlyHint") is True


def test_streamable_http_discovery_over_loopback(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    process, port = _start_http_server(state)
    try:
        _record(
            state_dir=str(state),
            transport="streamable_http",
            command=None,
            args=[],
            cwd=None,
            env={},
            url=f"http://127.0.0.1:{port}/mcp",
            allow_loopback_http=True,
        )

        async def scenario(runtime: McpRuntime):
            return await runtime.discover("demo", authorization_scope="test")

        result = _run(scenario)
        assert "echo" in [tool["name"] for tool in result.tools]
        assert result.connection.transport.value == "streamable_http"
    finally:
        process.terminate()
        process.communicate(timeout=5)


@pytest.mark.parametrize("protocol", ["2025-11-25", "2026-07-28"])
@pytest.mark.parametrize("transport", ["stdio", "streamable_http"])
def test_both_pinned_protocols_discover_and_call_over_both_transports(
    tmp_path, protocol, transport
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    overrides = {"protocol": protocol}
    process = None
    if transport == "streamable_http":
        process, port = _start_http_server(state)
        overrides.update(
            transport="streamable_http",
            command=None,
            args=[],
            cwd=None,
            env={},
            url=f"http://127.0.0.1:{port}/mcp",
            allow_loopback_http=True,
        )
    try:
        _record(state_dir=str(state), **overrides)

        async def scenario(runtime: McpRuntime):
            discovery = await runtime.discover("demo", authorization_scope="test")
            call = await runtime.call_read("demo", "echo", {"text": "ping"}, authorization_scope="test")
            return discovery, call

        discovery, call = _run(scenario)
        assert discovery.connection.protocol == protocol
        assert call.state.value == "succeeded"
        assert call.result["content"][0]["text"] == "ping"
    finally:
        if process is not None:
            process.terminate()
            process.communicate(timeout=5)


def test_a_bound_discovery_freezes_only_the_bound_tools(tmp_path) -> None:
    from yanxu_harness.tools import ToolEffect

    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))
    binding = mcp_runtime.read_only_binding("echo")

    async def scenario(runtime: McpRuntime):
        return await runtime.discover(
            "demo", authorization_scope="project:alpha", bindings={"echo": binding}
        )

    result = _run(scenario)

    assert result.snapshot is not None
    assert [entry.remote_name for entry in result.snapshot.entries] == ["echo"]
    excluded = {item.remote_name for item in result.snapshot.exclusions}
    assert {"add", "bump", "fail", "hang", "noisy"} <= excluded
    assert binding.effects == frozenset({ToolEffect.READ})


def test_discovery_refuses_an_unconfigured_or_disabled_server(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    record = _record(state_dir=str(state), enabled=False)

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as unknown:
            await runtime.discover("ghost", authorization_scope="test")
        with pytest.raises(McpRuntimeError) as disabled:
            await runtime.discover("demo", authorization_scope="test")
        return unknown.value, disabled.value

    unknown_error, disabled_error = _run(scenario)
    assert "not_configured" in str(unknown_error)
    assert "disabled" in str(disabled_error)
    assert record.enabled is False


def test_a_missing_sdk_is_reported_without_spawning_anything(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))

    spawned: list[object] = []

    def forbidden(*args, **kwargs):
        spawned.append(args)
        raise AssertionError("a missing SDK must not spawn a server")

    monkeypatch.setattr(mcp_runtime, "sdk_available", lambda: False)
    monkeypatch.setattr(mcp_runtime.subprocess, "Popen", forbidden)

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as refusal:
            await runtime.discover("demo", authorization_scope="test")
        return refusal.value

    error = _run(scenario)
    assert "dependency_missing" in str(error)
    assert "yanxu-harness[mcp]" in str(error)
    assert spawned == []
    assert runtime_status_state("demo") == "dependency_missing"


def runtime_status_state(server_id: str) -> str:
    """Status is a pure, zero-probe read: build a fresh runtime and ask it."""

    runtime = McpRuntime()
    try:
        return runtime.status(server_id)["state"]
    finally:
        asyncio.run(runtime.close())


def test_a_failed_connect_is_explicit_and_not_cached_as_ready(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state), env={"DEMO_STATE": str(state), "DEMO_DIE_ON_START": "1"})

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as refusal:
            await runtime.discover("demo", authorization_scope="test")
        return refusal.value, runtime.status("demo")

    error, status = _run(scenario)
    assert "connect_failed" in str(error)
    assert status["state"] == "failed"
    assert status["last_error"], "a failed connect must leave an explainable, bounded reason"
    assert (state / "server.pid").exists() is False, "the server died before announcing itself"


def test_the_directory_bound_is_refused_not_truncated(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state), env={"DEMO_STATE": str(state), "DEMO_PAD_TOOLS": "300"})

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as refusal:
            await runtime.discover("demo", authorization_scope="test")
        return refusal.value

    error = _run(scenario)
    assert "catalog_rejected" in str(error) or "connect_failed" in str(error)
    assert "256" in str(error)


def test_two_authorization_scopes_get_two_connections(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))

    async def scenario(runtime: McpRuntime):
        first = await runtime.discover("demo", authorization_scope="project:alpha")
        second = await runtime.discover("demo", authorization_scope="project:beta")
        again = await runtime.discover("demo", authorization_scope="project:alpha")
        return first.connection, second.connection, again.connection

    alpha, beta, alpha_again = _run(scenario)
    assert alpha.connection_id != beta.connection_id
    assert alpha.authorization_scope == "project:alpha"
    assert beta.authorization_scope == "project:beta"
    assert alpha_again.connection_id == alpha.connection_id, "the same scope must reuse its connection"


def test_closing_the_runtime_leaves_no_stdio_orphan(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))
    runtime = McpRuntime()

    async def scenario():
        await runtime.discover("demo", authorization_scope="test")
        pid_path = state / "server.pid"
        assert pid_path.is_file(), "the demo server announces its pid at startup"
        pid = int(pid_path.read_text(encoding="utf-8").strip())
        assert child_is_alive(pid)
        await runtime.close()
        return pid

    pid = asyncio.run(scenario())

    deadline = time.monotonic() + 5
    while child_is_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not child_is_alive(pid), "the stdio child survived the manager's close"
    assert runtime.status("demo")["state"] in {"idle", "disabled"}


@pytest.mark.parametrize("join_again", [True, False])
def test_cancelling_the_caller_during_close_keeps_the_real_supervisor_owned(monkeypatch, join_again):
    async def scenario():
        closing, release = asyncio.Event(), asyncio.Event()

        class Manager:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                closing.set()
                await release.wait()

        monkeypatch.setattr(mcp_runtime, "McpClientManager", Manager)
        runtime = McpRuntime()
        await runtime._ensure_manager()
        owner = runtime._supervisor
        first = asyncio.create_task(runtime.close())
        await asyncio.wait_for(closing.wait(), timeout=2)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        try:
            assert runtime._supervisor is owner
            with pytest.raises(McpRuntimeError, match="closing"):
                await runtime._ensure_manager()
        finally:
            release.set()
            if join_again:
                await runtime.close()
            else:
                await owner
                await asyncio.sleep(0)
        assert owner.done() and not runtime.loop_bound
        await runtime._ensure_manager()
        await runtime.close()

    asyncio.run(scenario())


def test_an_open_already_waiting_cannot_reuse_a_manager_that_started_shutting_down(monkeypatch):
    async def scenario():
        starting, allow_start, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class Manager:
            async def __aenter__(self):
                starting.set()
                await allow_start.wait()
                return self

            async def __aexit__(self, *args):
                await release.wait()

        monkeypatch.setattr(mcp_runtime, "McpClientManager", Manager)
        runtime = McpRuntime()
        opening = asyncio.create_task(runtime._ensure_manager())
        await asyncio.wait_for(starting.wait(), timeout=2)
        closing = asyncio.create_task(runtime.close())
        await runtime._stop.wait()
        allow_start.set()
        try:
            with pytest.raises(McpRuntimeError, match="closing"):
                await opening
        finally:
            release.set()
            await closing

    asyncio.run(scenario())


def test_a_shutdown_timeout_does_not_report_completion_before_supervisor_cleanup(monkeypatch):
    async def scenario():
        cleanup = asyncio.Event()

        class Manager:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                try:
                    await asyncio.Event().wait()
                finally:
                    await asyncio.sleep(0)
                    cleanup.set()

        monkeypatch.setattr(mcp_runtime, "McpClientManager", Manager)
        runtime = McpRuntime()
        await runtime._ensure_manager()
        owner = runtime._supervisor
        wait_for = asyncio.wait_for

        async def short_wait(task, timeout):
            return await wait_for(task, timeout=0.02)

        monkeypatch.setattr(asyncio, "wait_for", short_wait)
        await runtime.close()
        assert cleanup.is_set() and owner.done()
        assert not runtime.loop_bound

    asyncio.run(scenario())


def test_the_runtime_refuses_a_second_event_loop(tmp_path) -> None:
    """活连接不得跨 loop 交接；关闭也只能发生在它出生的那个 loop 上。"""

    import threading

    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))
    runtime = McpRuntime()
    discovered = threading.Event()
    release = threading.Event()
    outcome: dict[str, object] = {}

    def owner() -> None:
        async def run_owner():
            await runtime.discover("demo", authorization_scope="test")
            discovered.set()
            # Stay on this loop while the other loop tries to reach in.
            await asyncio.to_thread(release.wait, 20)
            await runtime.close()

        try:
            asyncio.run(run_owner())
        except BaseException as exc:  # pragma: no cover - surfaced below
            outcome["owner_error"] = exc

    thread = threading.Thread(target=owner, daemon=True)
    thread.start()
    try:
        assert discovered.wait(30), "the owner loop never discovered"

        async def intruder():
            with pytest.raises(McpRuntimeError) as refusal:
                await runtime.discover("demo", authorization_scope="test")
            return refusal.value

        error = asyncio.run(intruder())
        assert "loop_mismatch" in str(error)
    finally:
        release.set()
        thread.join(30)
    assert "owner_error" not in outcome, outcome.get("owner_error")


def test_status_never_probes_and_restarts_after_close(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))
    runtime = McpRuntime()

    assert runtime.status("demo")["state"] == "idle"
    assert not (state / "server.pid").exists(), "status() opened a connection"

    async def first():
        discovery = await runtime.discover("demo", authorization_scope="test")
        live = runtime.status("demo")
        assert live["state"] == "live"
        assert live["connection_generation"] >= 1
        assert live["runtime_generation"] == 1
        await runtime.close()
        assert runtime.status("demo")["state"] == "idle"
        return discovery

    live_connection_id = asyncio.run(first()).connection.connection_id

    # A closed runtime must be rebuildable, not a permanently broken object.
    async def again():
        try:
            return await runtime.discover("demo", authorization_scope="test")
        finally:
            await runtime.close()

    rebuilt = asyncio.run(again())
    # The adapter's generation is per-manager (it restarts at 1); the runtime's own
    # rebuild counter is the host-side fact that this is a new manager.
    assert rebuilt.connection.generation >= 1
    assert rebuilt.connection.connection_id != live_connection_id


def test_a_stdio_child_does_not_inherit_provider_secrets(tmp_path, monkeypatch) -> None:
    """stdio 的 env 是显式允许清单 + 作者配置，不是整个 `os.environ`。"""

    monkeypatch.setenv("STORYIDE_API_KEY", "provider-sentinel-never-inherit")
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_KEY", "provider-key-sentinel")
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))

    async def scenario(runtime: McpRuntime):
        return await runtime.call_read(
            "demo", "probe_env", {}, authorization_scope="test"
        )

    result = _run(scenario)
    names = set(__import__("json").loads(result.result["content"][0]["text"]))
    assert "STORYIDE_API_KEY" not in names
    assert "STORYIDE_PROVIDER_CONFIG_KEY" not in names
    assert "DEMO_STATE" in names, "the author's explicit env must be passed through"
    assert "PATH" in names, "the adapter's default whitelist still applies"


def test_pagination_is_followed_to_a_complete_directory(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state), env={"DEMO_STATE": str(state), "DEMO_PAGE_SIZE": "2"})

    async def scenario(runtime: McpRuntime):
        return await runtime.discover("demo", authorization_scope="test")

    result = _run(scenario)
    assert result.complete is True
    assert result.pages_read == 6
    assert len(result.tools) == 11


def test_a_repeated_pagination_cursor_is_refused(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(
        state_dir=str(state),
        env={"DEMO_STATE": str(state), "DEMO_PAGE_SIZE": "2", "DEMO_CURSOR_LOOP": "1"},
    )

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as refusal:
            await runtime.discover("demo", authorization_scope="test")
        return refusal.value, runtime.status("demo")

    error, status = _run(scenario)
    assert "repeated a pagination cursor" in str(error)
    assert "complete" not in str(error)
    assert status["state"] == "stale", "the socket is up but its directory is not trusted"


def test_the_catalog_byte_bound_is_refused_not_truncated(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(
        state_dir=str(state),
        env={"DEMO_STATE": str(state), "DEMO_PAD_SCHEMA_CHARS": str(3 * 1024 * 1024)},
        # The 3 MiB reply must reach the directory budget (2 MiB), not hit
        # the default 1 MiB frame ceiling before the catalog can be read.
        limits={"max_message_bytes": 4 * 1024 * 1024},
    )

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as refusal:
            await runtime.discover("demo", authorization_scope="test")
        return refusal.value

    error = _run(scenario)
    assert "tool directory exceeded 2097152 bytes" in str(error)


@pytest.mark.parametrize(("limit", "message_size"), [(16384, 32768), (1024 * 1024, 3 * 1024 * 1024)])
def test_a_single_frame_over_the_configured_limit_is_rejected_and_the_child_stops(
    tmp_path, monkeypatch, limit, message_size
) -> None:
    import anyio

    # Keep the real process handle until we can check the shutdown result.
    # A large, refused Windows frame leaves a paused Proactor reader in
    # Harness 0.8.0a1. Release its pipes before this test destroys the loop.
    processes = []
    open_process = anyio.open_process

    async def track_process(*args, **kwargs):
        process = await open_process(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(anyio, "open_process", track_process)
    state = tmp_path / "state"
    state.mkdir()
    _record(
        state_dir=str(state),
        env={"DEMO_STATE": str(state), "DEMO_PAD_SCHEMA_CHARS": str(message_size)},
        limits={"max_message_bytes": limit},
    )

    async def scenario(runtime: McpRuntime):
        with pytest.raises(McpRuntimeError) as refusal:
            await runtime.discover("demo", authorization_scope="test")
        await runtime.close()
        (process,) = processes
        try:
            assert process.returncode is not None
            assert not child_is_alive(process.pid)
        finally:
            await process.aclose()
        return str(refusal.value)

    message = _run(scenario)
    assert f"inbound frame exceeded {limit} bytes" in message
    assert not child_is_alive(int((state / "server.pid").read_text(encoding="utf-8").strip()))


def test_closing_one_connection_keeps_the_other_scope_alive(tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _record(state_dir=str(state))

    async def scenario(runtime: McpRuntime):
        await runtime.discover("demo", authorization_scope="project:alpha")
        await runtime.discover("demo", authorization_scope="project:beta")
        closed = await runtime.close_connection("demo", authorization_scope="project:alpha")
        beta = await runtime.call_read(
            "demo", "echo", {"text": "still"}, authorization_scope="project:beta"
        )
        scopes = {item["authorization_scope"] for item in runtime.connections()}
        return closed, beta, scopes

    closed, beta, scopes = _run(scenario)
    assert closed is True
    assert beta.state.value == "succeeded"
    assert scopes == {"project:beta"}


def test_a_cross_origin_redirect_is_not_followed(tmp_path) -> None:
    """凭据只去作者批准的那个目标：3xx 不跟随，跳转目标一个连接都收不到。"""

    import http.server
    import threading

    state = tmp_path / "state"
    state.mkdir()

    landed: list[tuple[str, int]] = []
    target = socket.socket()
    target.bind(("127.0.0.1", 0))
    target.listen(5)
    target.settimeout(0.2)
    target_port = int(target.getsockname()[1])
    stop = threading.Event()

    def accept_loop() -> None:
        while not stop.is_set():
            try:
                connection, address = target.accept()
            except OSError:
                continue
            landed.append(address)
            connection.close()

    thread = threading.Thread(target=accept_loop, daemon=True)
    thread.start()

    class Redirector(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/mcp")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):  # noqa: N802 - http.server API
            self.do_POST()

        def log_message(self, *_args):  # keep the test output clean
            return

    redirector = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
    redirect_port = int(redirector.server_address[1])
    serving = threading.Thread(target=redirector.serve_forever, daemon=True)
    serving.start()
    try:
        _record(
            state_dir=str(state),
            transport="streamable_http",
            command=None,
            args=[],
            cwd=None,
            env={},
            url=f"http://127.0.0.1:{redirect_port}/mcp",
            allow_loopback_http=True,
            protocol="2025-11-25",
        )

        async def scenario(runtime: McpRuntime):
            with pytest.raises(McpRuntimeError):
                await runtime.discover("demo", authorization_scope="test")

        _run(scenario)
        assert landed == [], "the client followed a redirect to another origin"
    finally:
        stop.set()
        redirector.shutdown()
        redirector.server_close()
        target.close()
        thread.join(2)


def test_a_failed_http_call_is_not_retried_by_the_client(tmp_path) -> None:
    """HTTP 传输上远端错误也只发一次：不自动重发 POST。"""

    state = tmp_path / "state"
    state.mkdir()
    process, port = _start_http_server(state)
    try:
        _record(
            state_dir=str(state),
            transport="streamable_http",
            command=None,
            args=[],
            cwd=None,
            env={},
            url=f"http://127.0.0.1:{port}/mcp",
            allow_loopback_http=True,
        )

        async def scenario(runtime: McpRuntime):
            return await runtime.call_read(
                "demo", "error_rpc", {}, authorization_scope="test"
            )

        result = _run(scenario)
        assert result.state.value == "unknown", "a dispatched call with no terminal answer is unknown"
        calls = (state / "error_rpc.calls").read_text(encoding="utf-8").split()
        assert calls == ["call"], f"the HTTP client re-sent the call: {calls}"
    finally:
        process.terminate()
        process.communicate(timeout=5)
