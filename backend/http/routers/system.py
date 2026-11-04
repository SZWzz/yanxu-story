"""System health and browser configuration HTTP routes."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...agent_runtime.harness_runtime import installed_version
from ...bootstrap.runtime import AppRuntime
from ...themes import get_theme_css

logger = logging.getLogger("uvicorn.error")
UI_NOT_BUILT = "ui_not_built"

api_router = APIRouter()
health_router = APIRouter()


def _story_store_ready(runtime: AppRuntime) -> bool:
    try:
        context = runtime.project_contexts.get(
            runtime.config["storage"]["notes_dir"], runtime.project_id
        )
        context.story_store.list_projects(ensure_default=False)
    except Exception:
        logger.warning("Readiness probe failed", exc_info=True)
        return False
    return True


def _ui_index_ready(request: Request) -> bool:
    return (Path(request.app.state.static_root) / "index.html").is_file()


@api_router.get("/config", tags=["System"])
async def get_config(request: Request):
    """Return only browser-safe settings from this app's runtime."""

    runtime: AppRuntime = request.app.state.runtime
    settings = runtime.config
    options = runtime.options
    theme = str(options.get("default_theme") or "light").strip() or "light"
    if not get_theme_css(str(request.app.state.themes_dir), theme):
        theme = "light"
    context = runtime.project_contexts.get(settings["storage"]["notes_dir"], runtime.project_id)
    return {
        "name": settings["app"]["name"],
        "version": settings["app"]["version"],
        "harnessVersion": installed_version(),
        # 桌面版与浏览器版都显示同一个位置：界面上的「工作区」必须就是后端真正写入的
        # 那份 vault。backend 已把 notes_dir 解析成绝对路径（AppRuntime.vault_root），
        # 所以进程当前目录变了也不会换一个位置。
        "workspaceRoot": str(runtime.vault_root),
        "searchEnabled": settings["search"]["enabled"],
        "demoMode": runtime.demo_mode,
        "alreadyDonated": options["already_donated"],
        "autosaveDelayMs": options["autosave_delay_ms"],
        "defaultTheme": theme,
        "uploadMaxNoteMb": options["upload_max_note_mb"],
        "sharePublicOrigin": options["share_public_origin"],
        "story": {
            "projectId": runtime.project_id,
            "proposalsRequireReview": True,
            "schemaVersion": context.schema_info()["schema_version"],
        },
        "authentication": {"enabled": settings["authentication"].get("enabled", False)},
    }


@health_router.get("/health", tags=["System"])
async def health_check(request: Request):
    """Report liveness, story-state readiness and UI availability separately."""

    runtime: AppRuntime = request.app.state.runtime
    ready = _story_store_ready(runtime)
    ui = {"built": True} if _ui_index_ready(request) else {"built": False, "code": UI_NOT_BUILT}
    return {
        "status": "healthy" if ready else "degraded",
        "app": runtime.config["app"]["name"],
        "version": runtime.config["app"]["version"],
        "alive": True,
        "ready": ready,
        "ui": ui,
    }


@health_router.get("/health/live", tags=["System"])
async def health_live():
    """The process is up and serving; nothing else is implied."""

    return {"alive": True}


@health_router.get("/health/ready", tags=["System"])
async def health_ready(request: Request):
    """Story state is reachable; UI build state is reported but not gated here."""

    runtime: AppRuntime = request.app.state.runtime
    ready = _story_store_ready(runtime)
    payload = {"ready": ready, "ui": {"built": _ui_index_ready(request)}}
    if not ready:
        return JSONResponse(status_code=503, content=payload)
    return payload
