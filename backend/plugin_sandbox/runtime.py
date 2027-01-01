"""Host side of the sandboxed plugin process: spawn, JSON-RPC, timeouts, crash handling."""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .confinement import SandboxUnavailable, WindowsLaunch, build_launch

if TYPE_CHECKING:
    from .windows_appcontainer import NotesSnapshot
    from .windows_native import Process

WORKER_PATH = Path(__file__).with_name("worker.py")
DEFAULT_HOOK_TIMEOUT = 5.0
DEFAULT_ROUTE_TIMEOUT = 15.0
DEFAULT_TOOL_TIMEOUT = 10.0
DEFAULT_INIT_TIMEOUT = 20.0
MAX_STDOUT_LINE_BYTES = 16 * 1024 * 1024
MAX_CONCURRENT_HOST_CALLS = 8


def _apply_posix_limits() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        soft_nofile, hard_nofile = resource.getrlimit(resource.RLIMIT_NOFILE)
        cap = 512
        if soft_nofile == resource.RLIM_INFINITY or soft_nofile > cap:
            target_hard = hard_nofile if hard_nofile != resource.RLIM_INFINITY else cap
            resource.setrlimit(resource.RLIMIT_NOFILE, (min(cap, target_hard), hard_nofile))
    except (ImportError, OSError, ValueError):
        pass


def _terminate_process_tree(process: subprocess.Popen[str] | Process) -> None:
    if os.name != "nt":
        # Worker runs with start_new_session=True, so its pgid equals process.pid
        # even after the leader exits and a grandchild is still alive.
        try:
            pgid = os.getpgid(process.pid)
        except (OSError, ProcessLookupError):
            pgid = process.pid
        try:
            os.killpg(pgid, signal.SIGKILL)
            return
        except (OSError, ProcessLookupError):
            pass
    try:
        process.kill()
    except OSError:
        pass


class PluginProcessError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class PluginProcess:
    plugin_id: str
    package_dir: Path
    storage_dir: Path
    entry: str
    permissions: tuple[str, ...] = ()
    site_packages: tuple[Path, ...] = ()
    notes_read_dir: Path | None = None
    project_id: str | None = None
    host_handler: Any = None
    config: dict[str, Any] = field(default_factory=dict)
    hook_timeout: float = DEFAULT_HOOK_TIMEOUT
    route_timeout: float = DEFAULT_ROUTE_TIMEOUT
    tool_timeout: float = DEFAULT_TOOL_TIMEOUT
    publisher_fingerprint: str = ""
    plugins_root: Path | None = None
    verify_worker_copy: Callable[[Path], None] | None = None
    _process: subprocess.Popen[str] | Process | None = field(default=None, init=False, repr=False)
    _snapshot: NotesSnapshot | None = field(default=None, init=False, repr=False)
    _windows: ExitStack | None = field(default=None, init=False, repr=False)
    _responses: queue.Queue[dict[str, Any]] = field(default_factory=queue.Queue, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _log_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _write_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _next_id: int = field(default=1, init=False, repr=False)
    _stderr_tail: list[str] = field(default_factory=list, init=False, repr=False)
    _host_call_slots: threading.Semaphore = field(
        default_factory=lambda: threading.Semaphore(MAX_CONCURRENT_HOST_CALLS),
        init=False,
        repr=False,
    )

    def start(self) -> dict[str, Any]:
        if self._process is not None and self._process.poll() is None:
            raise PluginProcessError("already_running", f"plugin {self.plugin_id} is already running")
        if self._process is not None:
            self._kill()
        try:
            command = build_launch(
                python=sys.executable,
                worker_path=WORKER_PATH,
                package_dir=self.package_dir,
                storage_dir=self.storage_dir,
                permissions=self.permissions,
                site_packages=tuple(path.resolve() for path in self.site_packages),
                notes_read_dir=self.notes_read_dir,
            )
        except SandboxUnavailable as exc:
            raise PluginProcessError("sandbox_unavailable", str(exc)) from exc

        package, storage, notes = self.package_dir, self.storage_dir, self.notes_read_dir
        if isinstance(command, WindowsLaunch):
            try:
                from . import windows_appcontainer

                with ExitStack() as stack:
                    self._process, package, storage, self._snapshot = windows_appcontainer.start(
                        stack, frozen=command.frozen, worker_path=WORKER_PATH, package_dir=package,
                        site_packages=self.site_packages, permissions=self.permissions, notes_read_dir=notes,
                        storage_dir=storage, project_id=self.project_id, publisher=self.publisher_fingerprint,
                        plugins_root=self.plugins_root, verify_worker_copy=self.verify_worker_copy,
                    )
                    notes = self._snapshot.target if self._snapshot else None
                    self._windows = stack.pop_all()
            except (OSError, ImportError, ValueError, AttributeError, KeyError) as exc:
                raise PluginProcessError(
                    "sandbox_unavailable", f"Windows AppContainer 无法启动插件。{exc}",
                ) from exc
        else:
            self._process = self._start_subprocess(command)
        try:
            threading.Thread(target=self._read_stdout, name=f"plugin-{self.plugin_id}-out", daemon=True).start()
            threading.Thread(target=self._read_stderr, name=f"plugin-{self.plugin_id}-err", daemon=True).start()
            return self._request("initialize", {
                "package_dir": str(package),
                "storage_dir": str(storage),
                "permissions": list(self.permissions),
                "entry": self.entry,
                "notes_dir": str(notes) if notes else "",
                "project_id": self.project_id or "",
                "config": self.config,
            }, timeout=DEFAULT_INIT_TIMEOUT)
        except BaseException:
            self._kill()
            raise

    def _start_subprocess(self, command: list[str]) -> subprocess.Popen[str]:
        self.package_dir.mkdir(parents=True, exist_ok=True)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "HOME": str(self.storage_dir),
            "TMPDIR": str(self.storage_dir / "tmp"),
        }
        if os.name == "nt":
            # An explicit Windows process environment needs SystemRoot for
            # Winsock initialization (asyncio imports _overlapped on startup).
            if os.environ.get("SystemRoot"):
                env["SystemRoot"] = os.environ["SystemRoot"]
            env["USERPROFILE"] = str(self.storage_dir)
            env["APPDATA"] = str(self.storage_dir)
        (self.storage_dir / "tmp").mkdir(parents=True, exist_ok=True)
        return subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=str(self.package_dir),
            env=env,
            start_new_session=os.name != "nt",
            preexec_fn=_apply_posix_limits if os.name != "nt" else None,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def hook(self, name: str, **params: Any) -> Any:
        response = self._request("hook", {"name": name, **params}, timeout=self.hook_timeout)
        return response

    def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        return self._request(
            "tool",
            {"name": name, "arguments": arguments},
            timeout=timeout or self.tool_timeout,
        )

    def route(
        self,
        *,
        method: str,
        path: str,
        query: str,
        headers: dict[str, str],
        body: bytes,
    ) -> dict[str, Any]:
        import base64

        return self._request(
            "route",
            {
                "method": method,
                "path": path,
                "query": query,
                "headers": headers,
                "body": base64.b64encode(body).decode("ascii"),
            },
            timeout=self.route_timeout,
        )

    def stop(self, timeout: float = 3.0) -> None:
        process = self._process
        if process is None:
            return
        try:
            if process.poll() is None:
                try:
                    self._request("shutdown", {}, timeout=timeout)
                except PluginProcessError:
                    pass
                process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _terminate_process_tree(process)
        finally:
            self._kill()

    def stderr_tail(self) -> list[str]:
        with self._log_lock:
            return list(self._stderr_tail[-20:])

    def _request(self, method: str, params: dict[str, Any], *, timeout: float) -> Any:
        process = self._process
        if process is None or process.poll() is not None or process.stdin is None:
            raise PluginProcessError("not_running", f"plugin {self.plugin_id} is not running")
        with self._lock:
            if self._snapshot is not None and method in {"hook", "route", "tool"}:
                try:
                    self._snapshot.refresh()
                except OSError as exc:
                    self._kill()
                    raise PluginProcessError("notes_unavailable", "无法更新插件的只读作品副本。") from exc
            request_id = self._next_id
            self._next_id += 1
            try:
                with self._write_lock:
                    process.stdin.write(json.dumps({"id": request_id, "method": method, "params": params},
                                                   ensure_ascii=False) + "\n")
                    process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._kill()
                raise PluginProcessError("crashed", f"plugin {self.plugin_id} died: {exc}") from exc

            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._kill()
                    raise PluginProcessError(
                        "timeout", f"plugin {self.plugin_id} did not answer {method} in {timeout:.0f}s"
                    )
                try:
                    # Check for early worker exit even when no reply was queued.
                    response = self._responses.get(timeout=min(remaining, 0.25))
                except queue.Empty:
                    if process.poll() is not None:
                        raise PluginProcessError(
                            "crashed", f"plugin {self.plugin_id} exited during {method} ({process.returncode})"
                        )
                    continue
                if response.get("id") != request_id:
                    # A late answer to a timed-out call: drop it, keep waiting for ours.
                    continue
                if not response.get("ok"):
                    error = response.get("error") or {}
                    raise PluginProcessError(
                        str(error.get("code") or "plugin_error"),
                        str(error.get("message") or "plugin call failed"),
                    )
                return response.get("result")

    def _kill(self) -> None:
        process, self._process = self._process, None
        self._snapshot = None
        windows, self._windows = self._windows, None
        if windows is not None:
            windows.close()
            return
        if process is not None:
            _terminate_process_tree(process)
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    stream and stream.close()
                except OSError:
                    pass

    def _read_stdout(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        while True:
            line = process.stdout.readline(MAX_STDOUT_LINE_BYTES + 1)
            if not line:
                break
            if len(line) > MAX_STDOUT_LINE_BYTES and not line.endswith("\n"):
                with self._log_lock:
                    self._stderr_tail.append("non-protocol stdout: line exceeded size cap")
                _terminate_process_tree(process)
                break
            stripped = line.strip()
            if not stripped:
                continue
            try:
                message = json.loads(stripped)
            except json.JSONDecodeError:
                with self._log_lock:
                    self._stderr_tail.append(f"non-protocol stdout: {stripped[:200]}")
                continue
            if message.get("method") == "host_call":
                if self._host_call_slots.acquire(blocking=False):
                    threading.Thread(
                        target=self._run_host_call_with_slot, args=(message,), daemon=True
                    ).start()
                else:
                    self._send_host_error(message.get("id"), "host_busy", "too many concurrent host calls")
            else:
                self._responses.put(message)

    def _run_host_call_with_slot(self, message: dict[str, Any]) -> None:
        try:
            self._answer_host_call(message)
        finally:
            self._host_call_slots.release()

    def _send_host_error(self, request_id: Any, code: str, message: str) -> None:
        process = self._process
        if process is None or process.stdin is None:
            return
        response = {"id": request_id, "ok": False, "error": {"code": code, "message": message}}
        try:
            with self._write_lock:
                process.stdin.write(json.dumps(response, ensure_ascii=False) + "\n")
                process.stdin.flush()
        except (BrokenPipeError, OSError):
            return

    def _answer_host_call(self, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        params = message.get("params") or {}
        try:
            if self.host_handler is None:
                raise PluginProcessError("host_api_unavailable", "plugin host API is not available")
            result = self.host_handler(str(params.get("name") or ""), params.get("arguments") or {})
            response = {"id": request_id, "ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001 - the plugin receives a structured refusal
            response = {
                "id": request_id,
                "ok": False,
                "error": {
                    "code": str(getattr(exc, "code", "host_error")),
                    "message": str(exc),
                },
            }
        process = self._process
        if process is None or process.stdin is None:
            return
        try:
            with self._write_lock:
                process.stdin.write(json.dumps(response, ensure_ascii=False) + "\n")
                process.stdin.flush()
        except (BrokenPipeError, OSError):
            return

    def _read_stderr(self) -> None:
        process = self._process
        if process is None or process.stderr is None:
            return
        for line in process.stderr:
            stripped = line.rstrip("\n")
            if not stripped:
                continue
            with self._log_lock:
                self._stderr_tail.append(stripped)
                del self._stderr_tail[:-40]
