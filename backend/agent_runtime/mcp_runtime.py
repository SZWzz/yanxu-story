"""MCP 连接的唯一 owner：在同一个 event loop 上连接、发现、调用、关闭。

为什么必须有一个 owner：`McpClientManager` 的连接对象活在它自己的 anyio task group 里，
跨 event loop 交接活连接不只是「不支持」，而是会让关闭与超时落在另一个 loop 的时钟上。
所以这里把「谁能在哪个 loop 上碰连接」写成显式规则：

* 第一次使用时在**当前** loop 上 `__aenter__` 一个 manager，并记下 loop 身份；
* 之后从另一个 loop 调进来 → ``loop_mismatch``，拒绝交接，不静默重建；
* `close()` 在同一个 loop 上关连接；关完之后清空绑定，同一个进程可以重新构建
  （TestClient 多次启动、失败启动后重试都要能重建）。

它只做连接/目录/单次调用这三件事。授权、审批、账本、结果归一属于宿主既有网关
（YMC03–YMC05 接上去）；这里不写第二本账，也不决定效果。

导入规则：模块级只 import Harness 的 MCP 适配（它不会拉起 SDK）。真正的 SDK 读取
通过 `sdk_available()`/manager 的惰性边界，基础安装导入本模块是安全的。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import subprocess  # noqa: F401  (kept importable so tests can assert "no spawn")
import time
from typing import Any, Mapping

from yanxu_harness.integrations.mcp import (
    McpCallResult,
    McpClientManager,
    McpConfigurationError,
    McpError,
    McpExtraMissing,
    McpSchemaError,
    McpToolBinding,
    McpToolAdapter,
    McpToolDirectory,
    SecretRedactor,
    check_schema_document,
    discover_catalog,
    sdk_available,
)
from yanxu_harness.integrations.mcp.errors import McpProtocolError
from yanxu_harness.tools import EffectState, ToolEffect, ToolExecutionResult

from .. import mcp_secrets, mcp_settings

__all__ = [
    "McpRuntime",
    "McpRuntimeError",
    "RuntimeDiscovery",
    "read_only_binding",
    "runtime_mcp",
]

#: Bounded error text kept for diagnostics; never the full remote payload.
MAX_STATUS_ERROR_CHARS = 500
MAX_TOOL_DESCRIPTION_CHARS = 2000
#: How much of a discovery listing the author surface may carry.
MAX_DISCOVERY_TOOLS_IN_DTO = 256


class McpRuntimeError(RuntimeError):
    """A host-level refusal: ``code: message`` with a stable, greppable code."""


def read_only_binding(remote_name: str, *, policy_revision: str = "1") -> McpToolBinding:
    """The *host's* decision that one remote tool is read-only.

    Remote ``readOnlyHint`` never calls this on its own; the grant (YMC03) or a test
    names the tool explicitly.
    """

    return McpToolBinding(
        remote_name,
        effects=frozenset({ToolEffect.READ}),
        policy_revision=policy_revision,
    )


@dataclass(frozen=True)
class RuntimeDiscovery:
    """One bounded directory read (plus the frozen snapshot when bindings were given)."""

    server_id: str
    connection: Any
    tools: tuple[dict[str, Any], ...]
    complete: bool
    pages_read: int
    duration_seconds: float
    snapshot: Any | None = None
    excluded: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "server_id": self.server_id,
            "transport": self.connection.transport.value,
            "protocol": self.connection.protocol,
            "connection_generation": self.connection.generation,
            "complete": self.complete,
            "pages_read": self.pages_read,
            "duration_seconds": round(self.duration_seconds, 3),
            "tools": [dict(tool) for tool in self.tools],
            "excluded": list(self.excluded),
            "fingerprint": "" if self.snapshot is None else self.snapshot.fingerprint,
        }


@dataclass
class _Failure:
    scope: str
    message: str
    #: ``"connect"`` means no usable connection was established; ``"catalog"`` means the
    #: connection is live but its directory read/freeze failed, so no catalog is trusted.
    kind: str = "connect"
    at: float = field(default_factory=time.monotonic)


class McpRuntime:
    """The single owner of this process's MCP connections (one app runtime)."""

    def __init__(self) -> None:
        self._manager: McpClientManager | None = None
        self._loop_id: int | None = None
        #: How many managers this runtime has built. The adapter's per-manager
        #: connection generation restarts at 1 after a rebuild; *this* counter is the
        #: host-side "the runtime was rebuilt" fact, and the two are reported apart.
        self._runtime_generation = 0
        self._connections: dict[tuple[str, str], Any] = {}
        self._failures: dict[str, _Failure] = {}
        #: The supervisor task owns the manager's `async with`. anyio task groups must be
        #: entered and exited by the same task, so a request handler may *use* the manager
        #: but never owns its scope.
        self._supervisor: asyncio.Task | None = None
        self._ready: asyncio.Event | None = None
        self._stop: asyncio.Event | None = None
        self._startup_error: BaseException | None = None
        self._ensure_lock: asyncio.Lock | None = None

    # -- lifecycle -------------------------------------------------------

    @property
    def loop_bound(self) -> bool:
        return self._manager is not None

    def _check_loop(self) -> int:
        loop_id = id(asyncio.get_running_loop())
        if self._loop_id is not None and self._loop_id != loop_id:
            raise McpRuntimeError(
                "loop_mismatch: this MCP runtime is bound to another event loop; "
                "live connections are never handed across loops"
            )
        return loop_id

    def _check_open(self) -> None:
        if self._stop is not None and self._stop.is_set():
            raise McpRuntimeError("manager_closing: wait for the active MCP connections to close")

    async def _ensure_manager(self) -> McpClientManager:
        loop_id = self._check_loop()
        self._check_open()
        if self._manager is not None:
            return self._manager
        if self._ensure_lock is None:
            self._ensure_lock = asyncio.Lock()
        lock = self._ensure_lock
        async with lock:
            if self._ensure_lock is not lock:
                raise McpRuntimeError("manager_closing: the previous MCP runtime was closed")
            self._check_open()
            if self._manager is not None:
                return self._manager
            if self._supervisor is not None and not self._supervisor.done():
                await self._await_ready()
                self._check_open()
                if self._manager is not None:
                    return self._manager
            self._loop_id = loop_id
            self._ready = asyncio.Event()
            self._stop = asyncio.Event()
            self._startup_error = None
            self._supervisor = asyncio.create_task(
                self._supervise(), name="storyide-mcp-runtime"
            )
            await self._await_ready()
            self._check_open()
            if self._manager is None:
                detail = self._startup_error
                raise McpRuntimeError(
                    "manager_unavailable: the MCP connection manager could not start"
                    + ("" if detail is None else f" ({type(detail).__name__})")
                )
            return self._manager

    async def _await_ready(self) -> None:
        ready = self._ready
        if ready is None:
            return
        try:
            await asyncio.wait_for(ready.wait(), timeout=5.0)
        except asyncio.TimeoutError as exc:  # pragma: no cover - defensive bound
            raise McpRuntimeError("manager_unavailable: the MCP manager did not start in time") from exc

    async def _supervise(self) -> None:
        manager = McpClientManager()
        stop = self._stop
        try:
            async with manager:
                self._manager = manager
                self._runtime_generation += 1
                if self._ready is not None:
                    self._ready.set()
                assert stop is not None
                await stop.wait()
        except BaseException as exc:  # noqa: BLE001 - reported through _startup_error
            self._startup_error = exc
        finally:
            self._manager = None
            self._connections.clear()
            if self._ready is not None:
                self._ready.set()

    async def close(self) -> None:
        """Stop new dispatch, close bounded, and forget the loop binding."""

        supervisor = self._supervisor
        if supervisor is None:
            return
        self._check_loop()
        stop = self._stop
        if stop is not None:
            stop.set()
        try:
            await asyncio.wait_for(asyncio.shield(supervisor), timeout=30.0)
        except asyncio.TimeoutError:  # pragma: no cover - the manager has its own grace
            supervisor.cancel()
            _, pending = await asyncio.wait({supervisor}, timeout=5.0)
            if pending:
                raise McpRuntimeError("close_timeout: MCP connections have not finished closing") from None
        finally:
            # Cancelling the request waiting here does not cancel the shielded
            # supervisor. Keep ownership so another close can join it.
            if supervisor.done():
                self._release_supervisor(supervisor)
            else:
                supervisor.add_done_callback(self._release_supervisor)

    def _release_supervisor(self, supervisor: asyncio.Task) -> None:
        if self._supervisor is not supervisor:
            return
        self._supervisor = None
        self._manager = None
        self._connections.clear()
        self._loop_id = None
        self._ready = None
        self._stop = None
        self._ensure_lock = None

    # -- discovery -------------------------------------------------------

    async def discover(
        self,
        server_id: str,
        *,
        authorization_scope: str,
        bindings: Mapping[str, McpToolBinding] | None = None,
    ) -> RuntimeDiscovery:
        """One bounded directory read; optionally frozen into a bound catalog.

        ``bindings is None`` is the author's explicit discovery: it lists tools and
        validates their input schemas, but freezes nothing and runs nothing.
        """

        started = time.monotonic()
        record = self._require_record(server_id)
        self._require_sdk()
        config = self._config_for(record, authorization_scope)
        redactor = SecretRedactor.from_config(config)
        manager = await self._ensure_manager()
        try:
            connection = await manager.connect(config)
        except McpError as exc:
            raise self._fail(server_id, authorization_scope, exc, redactor, code="connect_failed") from exc
        self._connections[(server_id, authorization_scope)] = connection
        self._failures.pop(server_id, None)

        if bindings is None:
            try:
                directory = await manager.list_tools(connection)
                self._refuse_duplicate_names(directory, server_id)
                tools = self._describe(directory, config, redactor)
            except McpError as exc:
                manager.invalidate_catalog(
                    connection,
                    f"{server_id}: the catalog read did not complete ({type(exc).__name__}); "
                    "run discovery again",
                )
                raise self._fail(
                    server_id,
                    authorization_scope,
                    exc,
                    redactor,
                    code="catalog_rejected",
                    kind="catalog",
                ) from exc
            return RuntimeDiscovery(
                server_id=server_id,
                connection=connection,
                tools=tools,
                complete=directory.complete,
                pages_read=directory.pages_read,
                duration_seconds=time.monotonic() - started,
            )

        try:
            snapshot = await discover_catalog(
                manager, connection, config=config, bindings=dict(bindings)
            )
        except McpError as exc:
            raise self._fail(
                server_id,
                authorization_scope,
                exc,
                redactor,
                code="catalog_rejected",
                kind="catalog",
            ) from exc
        return RuntimeDiscovery(
            server_id=server_id,
            connection=connection,
            tools=tuple(
                {
                    "name": entry.remote_name,
                    "alias": entry.alias,
                    "title": entry.title,
                    "description": entry.description[:MAX_TOOL_DESCRIPTION_CHARS],
                    "annotations": dict(entry.annotations),
                    "tool_version": entry.version,
                    "schema_ok": True,
                    "schema_error": "",
                }
                for entry in snapshot.entries
            ),
            complete=snapshot.complete,
            pages_read=snapshot.pages_read,
            duration_seconds=time.monotonic() - started,
            snapshot=snapshot,
            excluded=tuple(item.remote_name for item in snapshot.exclusions),
        )

    # -- adapters (the bridge's input) -----------------------------------

    @staticmethod
    def _refuse_duplicate_names(directory: McpToolDirectory, server_id: str) -> None:
        """A directory that names the same tool twice is not a catalog we can freeze.

        The pinned adapter's alias guard treats "same owner" as fine (it is comparing local
        aliases), so two descriptors named ``dup`` would produce two entries with one alias —
        and a later lookup would silently pick the first. Refusing here keeps "one alias, one
        definition" true without editing the vendored release.
        """

        seen: set[str] = set()
        duplicates: set[str] = set()
        for descriptor in directory.descriptors:
            if descriptor.name in seen:
                duplicates.add(descriptor.name)
            seen.add(descriptor.name)
        if duplicates:
            raise McpRuntimeError(
                f"catalog_rejected: {server_id} listed the same tool more than once: "
                + ", ".join(sorted(duplicates)[:8])
            )

    async def open_adapter(
        self,
        server_id: str,
        *,
        authorization_scope: str,
        bindings: Mapping[str, McpToolBinding],
    ) -> McpToolAdapter:
        """Connect (or reuse) and freeze a bound catalog into a gateway adapter.

        This is the deployment step: only the tools named in ``bindings`` become
        entries; everything else stays an exclusion. The adapter carries the frozen
        definition version and its dispatch guard, so a later refresh/revocation
        refuses to dispatch through it.
        """

        record = self._require_record(server_id)
        self._require_sdk()
        config = self._config_for(record, authorization_scope)
        redactor = SecretRedactor.from_config(config)
        manager = await self._ensure_manager()
        try:
            connection = await manager.connect(config)
            directory = await manager.list_tools(connection)
            self._refuse_duplicate_names(directory, server_id)
            snapshot = await discover_catalog(
                manager, connection, config=config, bindings=dict(bindings)
            )
        except McpError as exc:
            raise self._fail(
                server_id,
                authorization_scope,
                exc,
                redactor,
                code="catalog_rejected",
                kind="catalog",
            ) from exc
        self._connections[(server_id, authorization_scope)] = connection
        self._failures.pop(server_id, None)
        return McpToolAdapter(
            manager=manager,
            connection=connection,
            config=config,
            snapshot=snapshot,
        )

    # -- calls -----------------------------------------------------------

    async def call_read(
        self,
        server_id: str,
        remote_name: str,
        arguments: Mapping[str, Any],
        *,
        authorization_scope: str,
        timeout_seconds: float | None = None,
    ) -> ToolExecutionResult:
        """One read-only remote call through the adapter (no second ledger).

        The host decides the effect (READ); a remote ``readOnlyHint`` never does. This
        is the direct path used by tests and by YMC03's read-only chain; the write path
        (YMC04) goes through the host gateway with a concrete preview and the ledger.
        """

        adapter = await self.open_adapter(
            server_id,
            authorization_scope=authorization_scope,
            bindings={remote_name: read_only_binding(remote_name)},
        )
        entry = adapter.snapshot.entry(remote_name)
        if entry is None:  # pragma: no cover - discover_catalog refuses a missing binding
            raise McpRuntimeError(f"catalog_rejected: {server_id} does not offer {remote_name!r}")
        if timeout_seconds is not None:
            adapter = type(adapter)(
                manager=adapter.manager,
                connection=adapter.connection,
                config=adapter.config,
                snapshot=adapter.snapshot,
                deadline_seconds=lambda _context, _t=timeout_seconds: _t,
            )
        return await adapter.invoke(entry, _CallContext(), arguments)

    async def close_connection(self, server_id: str, *, authorization_scope: str) -> bool:
        """Close exactly one connection; other scopes keep their live connections."""

        key = (server_id, authorization_scope)
        connection = self._connections.get(key)
        manager = self._manager
        if connection is None or manager is None:
            return False
        self._check_loop()
        await manager.close_connection(connection)
        self._connections.pop(key, None)
        return True

    # -- status ----------------------------------------------------------

    def status(self, server_id: str) -> dict[str, Any]:
        """A zero-probe, bounded status (never connects, never lists)."""

        record = mcp_settings.get_server(server_id)
        base: dict[str, Any] = {
            "server_id": server_id,
            "state": "not_configured",
            "reason": "",
            "sdk_available": None,
            "config_revision": None,
            "authorization_scope": "",
            "connection_generation": None,
            "runtime_generation": self._runtime_generation,
            "last_error": "",
        }
        if record is None:
            base["reason"] = "no such MCP server is configured"
            return base
        base["config_revision"] = record.revision
        if not record.enabled:
            base["state"] = "disabled"
            base["reason"] = "the author disabled this server"
            return base
        available = sdk_available()
        base["sdk_available"] = available
        live = self._live_connection(server_id)
        failure = self._failures.get(server_id)
        if live is not None:
            base.update(
                authorization_scope=live.authorization_scope,
                connection_generation=live.generation,
            )
            if failure is not None and failure.kind == "catalog":
                # The socket is up, but the directory it would dispatch against is not a
                # trusted fact: that is "stale", not "ready".
                base.update(
                    state="stale",
                    last_error=failure.message,
                    reason="the last catalog read did not complete; run discovery again",
                )
                return base
            base.update(state="live", reason="a live connection is held by this runtime")
            return base
        if failure is not None:
            base.update(state="failed", last_error=failure.message, authorization_scope=failure.scope)
            base["reason"] = "the last connection or catalog attempt failed"
            return base
        if not available:
            base["state"] = "dependency_missing"
            base["reason"] = "the optional MCP SDK is not installed in this deployment"
            return base
        base["state"] = "idle"
        base["reason"] = "configured and enabled; no connection is held by this runtime"
        return base

    def connections(self) -> tuple[dict[str, Any], ...]:
        return tuple(
            {
                "server_id": connection.server_id,
                "authorization_scope": connection.authorization_scope,
                "protocol": connection.protocol,
                "transport": connection.transport.value,
                "generation": connection.generation,
                "state": "live",
            }
            for connection in self._connections.values()
        )

    # -- internals -------------------------------------------------------

    def _live_connection(self, server_id: str) -> Any | None:
        manager = self._manager
        for (scoped_server, _scope), connection in self._connections.items():
            if scoped_server != server_id:
                continue
            if manager is None:
                continue
            if manager.connection_state(connection) == "live":
                return connection
        return None

    def _require_record(self, server_id: str) -> mcp_settings.McpServerRecord:
        record = mcp_settings.get_server(server_id)
        if record is None:
            raise McpRuntimeError(f"not_configured: no MCP server {server_id!r} is configured")
        if not record.enabled:
            raise McpRuntimeError(f"disabled: MCP server {server_id!r} is disabled by the author")
        return record

    def _require_sdk(self) -> None:
        if sdk_available():
            return
        raise McpRuntimeError(
            "dependency_missing: the optional MCP SDK is not installed; "
            "pip install 'yanxu-harness[mcp]'"
        )

    def _config_for(self, record: mcp_settings.McpServerRecord, scope: str):
        # The credential/config revision is part of the connection identity: a rotation
        # must produce a different scope key instead of reusing a connection that was
        # opened with the old secret.
        revision = f"{record.revision}.{mcp_secrets.mcp_secret_revision(record.server_id)}"
        try:
            return mcp_settings.build_server_config(
                record, authorization_scope=scope, config_revision=revision
            )
        except mcp_settings.McpSettingsError as exc:
            raise McpRuntimeError(f"configuration_invalid: {exc}") from exc

    def _fail(
        self,
        server_id: str,
        scope: str,
        error: BaseException,
        redactor: SecretRedactor,
        *,
        code: str,
        kind: str = "connect",
    ) -> McpRuntimeError:
        if isinstance(error, McpExtraMissing):
            code = "dependency_missing"
        elif isinstance(error, McpProtocolError) and "more than" in str(error):
            code = "catalog_rejected"
        raw = f"{type(error).__name__}: {error}"
        message = redactor.text(raw)[:MAX_STATUS_ERROR_CHARS]
        self._failures[server_id] = _Failure(scope=scope, message=message, kind=kind)
        return McpRuntimeError(f"{code}: {message}")

    def _describe(
        self,
        directory: McpToolDirectory,
        config: Any,
        redactor: SecretRedactor,
    ) -> tuple[dict[str, Any], ...]:
        """Bounded, secret-free DTOs; schema validity is checked, not assumed."""

        described: list[dict[str, Any]] = []
        for descriptor in directory.descriptors[:MAX_DISCOVERY_TOOLS_IN_DTO]:
            schema_ok = True
            schema_error = ""
            try:
                check_schema_document(
                    descriptor.name,
                    descriptor.input_schema,
                    max_bytes=config.limits.max_schema_bytes,
                )
            except McpSchemaError as exc:
                schema_ok = False
                schema_error = redactor.text(str(exc))[:MAX_STATUS_ERROR_CHARS]
            except (McpConfigurationError, ValueError) as exc:  # pragma: no cover - defensive
                schema_ok = False
                schema_error = redactor.text(f"{type(exc).__name__}: {exc}")[:MAX_STATUS_ERROR_CHARS]
            described.append(
                {
                    "name": descriptor.name,
                    "title": descriptor.title,
                    "description": descriptor.description[:MAX_TOOL_DESCRIPTION_CHARS],
                    "annotations": dict(descriptor.annotations),
                    "schema_ok": schema_ok,
                    "schema_error": schema_error,
                }
            )
        return tuple(described)


def runtime_mcp(runtime: Any) -> McpRuntime:
    """The app runtime's single MCP owner (created on first use, never per call)."""

    existing = getattr(runtime, "mcp_runtime", None)
    if isinstance(existing, McpRuntime):
        return existing
    created = McpRuntime()
    setattr(runtime, "mcp_runtime", created)
    return created


@dataclass(frozen=True)
class _CallContext:
    """The minimal context the adapter reads (cancellation + optional deadline label)."""

    cancellation: Any = None

    def label(self, _name: str) -> Any:
        return None


def _state_name(state: EffectState) -> str:  # pragma: no cover - convenience for scripts
    return state.value
