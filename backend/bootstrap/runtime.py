"""Per-application resources and request-local runtime binding."""

from __future__ import annotations

from collections.abc import Iterator, MutableMapping
from contextvars import ContextVar, Token
from pathlib import Path
from threading import RLock
from typing import Any

from .config import ConfigSnapshot


class AppRuntime:
    """Resources whose lifetime and project scope belong to one FastAPI app."""

    def __init__(self, snapshot: ConfigSnapshot) -> None:
        from ..project_context import ProjectContextRegistry

        self.snapshot = snapshot
        self.config = snapshot.as_dict()
        self.project_id = snapshot.project_id
        self.demo_mode = snapshot.demo_mode
        self.options = dict(snapshot.options)
        self.rate_limit_enabled = bool(self.options.get("rate_limit_enabled", self.demo_mode))
        self.vault_root = Path(self.config["storage"]["notes_dir"]).expanduser().resolve()
        self.project_contexts = ProjectContextRegistry(default_project_id=self.project_id)
        self.plugin_manager: Any | None = None
        self.agent_service: Any | None = None
        self.agent_service_root: str = ""
        # A switched-away vault may still own live turns and budget handles.
        self.inactive_agent_services: dict[str, Any] = {}
        self.agent_service_lock = RLock()
        self.local_rag_model_manager: Any | None = None
        #: YMC02：本 app 唯一的 MCP 连接 owner（惰性创建，随 lifespan 关闭）。
        self.mcp_runtime: Any | None = None
        self.note_index_task: Any | None = None
        self.plugin_routes_registered = False
        self.started = False


_CURRENT_RUNTIME: ContextVar[AppRuntime | None] = ContextVar("storyide_runtime", default=None)
_DEFAULT_RUNTIME: AppRuntime | None = None


def set_default_runtime(runtime: AppRuntime) -> None:
    global _DEFAULT_RUNTIME
    _DEFAULT_RUNTIME = runtime


def current_runtime() -> AppRuntime:
    runtime = _CURRENT_RUNTIME.get() or _DEFAULT_RUNTIME
    if runtime is None:
        raise RuntimeError("StoryIDE app runtime has not been configured")
    return runtime


def bind_runtime(runtime: AppRuntime) -> Token[AppRuntime | None]:
    return _CURRENT_RUNTIME.set(runtime)


def reset_runtime(token: Token[AppRuntime | None]) -> None:
    _CURRENT_RUNTIME.reset(token)


class RuntimeBindingMiddleware:
    """Bind the selected app runtime while one ASGI call is being handled."""

    def __init__(self, app, *, runtime: AppRuntime) -> None:
        self.app = app
        self.runtime = runtime

    async def __call__(self, scope, receive, send) -> None:
        token = bind_runtime(self.runtime)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_runtime(token)


class ConfigProxy(MutableMapping[str, Any]):
    """Compatibility mapping that resolves against the active app runtime."""

    def __init__(self, path: tuple[str, ...] = ()) -> None:
        self._path = path

    def _target(self) -> dict[str, Any]:
        value: Any = current_runtime().config
        for part in self._path:
            value = value[part]
        if not isinstance(value, dict):
            raise TypeError("configuration path does not point to a mapping")
        return value

    def __getitem__(self, key: str) -> Any:
        value = self._target()[key]
        if isinstance(value, dict):
            return ConfigProxy((*self._path, key))
        return value

    def __setitem__(self, key: str, value: Any) -> None:
        self._target()[key] = value

    def __delitem__(self, key: str) -> None:
        del self._target()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._target())

    def __len__(self) -> int:
        return len(self._target())

    def __repr__(self) -> str:
        return repr(self._target())
