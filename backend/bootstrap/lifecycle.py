"""Own startup and shutdown ordering for each StoryIDE application runtime."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .runtime import AppRuntime, bind_runtime, reset_runtime

from ..vault_lock import vault_instance_lock

logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class LifecycleHooks:
    """App-specific adapters for services whose implementation lives elsewhere."""

    prepare_directories: Callable[[AppRuntime], Any]
    start_plugins: Callable[[AppRuntime, Any], Any]
    stop_plugins: Callable[[AppRuntime], Any]
    sweep_archives: Callable[[AppRuntime], Any]
    recover_story_jobs: Callable[[AppRuntime], Any]
    start_note_index: Callable[[AppRuntime], Any]
    recover_story_agents: Callable[[AppRuntime], Any]
    #: 启动时核对已安装 Harness 发行物（2026-11-24 审计 P2）。可选：没接就跳过。
    #: **失败不崩** —— 只记日志，让 `/health/ready` 去报 503。启动崩会把
    #: 「装错 wheel」变成「服务起不来」，作者连 `/health` 都看不到。
    verify_harness: Callable[[AppRuntime], Any] | None = None
    #: 启动时补一次过期备份（2026-11-28 审计 A2）。可选：没接就跳过。
    #: **失败不崩** —— 备份失败不该让应用起不来。
    ensure_backup: Callable[[AppRuntime], Any] | None = None


def _vault_root_for_lock(runtime: Any) -> Path | None:
    """The directory whose lock must be exclusive for this process.

    ``runtime.config["storage"]["notes_dir"]`` is what every request-time store
    resolves, and tests may repoint it at a temporary vault after the app was built.
    Locking the snapshot attribute instead would defend a directory the process is no
    longer writing (and touch the author's real vault from a test).
    """

    storage = (getattr(runtime, "config", None) or {}).get("storage") or {}
    raw = storage.get("notes_dir")
    if raw:
        return Path(raw).expanduser().resolve()
    snapshot = getattr(runtime, "vault_root", None)
    return Path(snapshot).expanduser().resolve() if snapshot is not None else None


def create_lifespan(runtime: AppRuntime, hooks: LifecycleHooks):
    """Return the one lifecycle boundary that owns this app's resources."""

    @asynccontextmanager
    async def lifespan(_application):
        token = bind_runtime(runtime)
        if runtime.started:
            reset_runtime(token)
            raise RuntimeError("StoryIDE app runtime is already started")
        runtime.started = True
        runtime.note_index_task = None
        plugin_startup_dispatched = False
        vault_lock = None
        try:
            hooks.prepare_directories(runtime)
            # One process per vault (A2). Acquired before any handler opens the story
            # database, released last on shutdown, and freed by the OS if we crash.
            vault_root = _vault_root_for_lock(runtime)
            if vault_root is not None:
                vault_lock = vault_instance_lock(vault_root)
                vault_lock.__enter__()
            if hooks.verify_harness is not None:
                try:
                    hooks.verify_harness(runtime)
                except Exception as exc:  # noqa: BLE001 - 启动不许因发行物不一致而崩
                    logger.warning(
                        "Harness runtime verification failed at startup: %s: %s",
                        type(exc).__name__,
                        exc,
                    )
            plugin_startup_dispatched = True
            hooks.start_plugins(runtime, _application)
            hooks.sweep_archives(runtime)
            if hooks.ensure_backup is not None:
                try:
                    hooks.ensure_backup(runtime)
                except Exception as exc:  # noqa: BLE001 - 备份失败不该让应用起不来
                    logger.warning(
                        "Startup backup failed: %s: %s", type(exc).__name__, exc
                    )
            hooks.recover_story_jobs(runtime)
            runtime.note_index_task = hooks.start_note_index(runtime)
            recovery = hooks.recover_story_agents(runtime)
            if inspect.isawaitable(recovery):
                await recovery
            yield
        finally:
            try:
                model_manager = runtime.local_rag_model_manager
                shutdown_models = getattr(model_manager, "shutdown", None)
                if callable(shutdown_models):
                    await asyncio.to_thread(shutdown_models)
            except Exception as exc:
                logger.warning("Local RAG model shutdown failed: %s", type(exc).__name__)
            # Every vault owner must settle before the shared MCP runtime closes.
            inactive_services = getattr(runtime, "inactive_agent_services", {})
            for service in (runtime.agent_service, *inactive_services.values()):
                try:
                    shutdown = getattr(service, "shutdown", None)
                    if callable(shutdown):
                        await shutdown()
                except Exception as exc:
                    logger.warning("Agent service shutdown failed: %s", type(exc).__name__)
            inactive_services.clear()
            try:
                # New dispatch is already stopped (the agent service ran first); now close
                # the manager bounded and let it reap its stdio process groups.
                mcp_runtime = getattr(runtime, "mcp_runtime", None)
                close_mcp = getattr(mcp_runtime, "close", None)
                if callable(close_mcp):
                    await close_mcp()
            except Exception as exc:
                logger.warning("MCP runtime shutdown failed: %s", type(exc).__name__)
            finally:
                # 关掉之后**不留缓存**：同一个进程里的下一次启动（TestClient 多次、嵌入宿主重建 app、
                # 失败启动后重试）必须构造新的 service。留着已 shutdown 的对象会被 `get_story_agent_service`
                # 直接复用 —— 实测形状是「创建会话 500」，而不是一个清楚的「未启动」错误。
                # 本地 RAG 模型管理器同一个道理（`manager_for_runtime` 也是「缓存里没有才新建」）。
                runtime.agent_service = None
                runtime.agent_service_root = ""
                # 关闭后不留 cache：下一次启动（TestClient 多次、失败启动重试）要能重新构建。
                runtime.mcp_runtime = None
                runtime.local_rag_model_manager = None
                try:
                    if runtime.note_index_task is not None:
                        await asyncio.gather(runtime.note_index_task, return_exceptions=True)
                except Exception as exc:
                    logger.warning("Note index warmup shutdown failed: %s", type(exc).__name__)
                finally:
                    try:
                        if plugin_startup_dispatched:
                            hooks.stop_plugins(runtime)
                    except Exception as exc:
                        logger.warning("Plugin shutdown failed: %s", type(exc).__name__)
                    finally:
                        if vault_lock is not None:
                            vault_lock.__exit__(None, None, None)
                        runtime.started = False
                        runtime.note_index_task = None
                        reset_runtime(token)

    return lifespan
