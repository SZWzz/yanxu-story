"""Own startup and shutdown ordering for each StoryIDE application runtime."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from .runtime import AppRuntime, bind_runtime, reset_runtime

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
        try:
            hooks.prepare_directories(runtime)
            plugin_startup_dispatched = True
            hooks.start_plugins(runtime, _application)
            hooks.sweep_archives(runtime)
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
            try:
                service = runtime.agent_service
                shutdown = getattr(service, "shutdown", None)
                if callable(shutdown):
                    await shutdown()
            except Exception as exc:
                logger.warning("Agent service shutdown failed: %s", type(exc).__name__)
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
                        runtime.started = False
                        runtime.note_index_task = None
                        reset_runtime(token)

    return lifespan
