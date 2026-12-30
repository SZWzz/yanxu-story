"""System health and browser configuration HTTP routes."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...licensing import license_path, license_status, license_summary
from ...licensing_gate import enforce_enabled
from ...auth.csrf import csrf_token_for_cookie, session_cookie_value
from ...auth.service import auth_required_in
from ...remote.identity_service import public_identity_config
from ...agent_runtime.harness_runtime import HarnessRuntimeMismatch, installed_version, verify_harness_runtime
from ...bootstrap.runtime import AppRuntime
from ...code_digest import describe_process_code
from ...themes import get_theme_css

logger = logging.getLogger("uvicorn.error")
UI_NOT_BUILT = "ui_not_built"

#: 进程启动时刻（P0-3）。`/health` 用它说「这份代码是什么时候开始跑的」。
#: 测试会 monkeypatch 它来模拟「进程启动之后代码又改了」。
_PROCESS_STARTED_AT = time.time()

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


def _harness_runtime_problem() -> str | None:
    """已安装 Harness 发行物与这个构建的契约是否一致（2026-11-24 审计 P2）。

    `verify_harness_runtime()` 只在 `CoreHarness.__init__` 里调用，而 `CoreHarness`
    在**跑回合时**才构造 —— 装错 wheel 时服务正常启动、`/health` 报 healthy，
    直到作者发第一条消息才炸。那是**假健康**。

    这里在健康探针里再问一次（`verify_harness_runtime` 有 `lru_cache`，进程内只算一次，
    不是每次请求都重读 dist-info）。返回 `None` 表示一致，否则返回诊断字符串。

    **不让启动直接崩**：那会把「装错 wheel」变成「服务起不来」，反而更难诊断。
    """
    try:
        verify_harness_runtime()
    except HarnessRuntimeMismatch as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - 探针本身不许把服务打挂
        logger.warning("Harness runtime probe failed", exc_info=True)
        return f"Harness 运行时校验失败：{type(exc).__name__}: {exc}"
    return None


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
    # P0-3：作者不看 `/health`，他看界面。服务器说代码旧了，界面就得说一句人话 ——
    # 否则「跑的是旧代码」这件事仍然只有运维知道。
    code = describe_process_code(_PROCESS_STARTED_AT)
    return {
        "name": settings["app"]["name"],
        "version": settings["app"]["version"],
        "harnessVersion": installed_version(),
        "codeStale": bool(code["stale"]),
        "codeStaleDetail": str(code.get("detail") or ""),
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
        # Bound to the signed session cookie, so a token is useless without that cookie.
        # API-key clients never need it; browsers normally pass the Origin check instead.
        "csrfToken": _csrf_token(request, settings),
        # 授权只是本地事实：状态、档位与"闸门是否开启"；不把 holder/签名带进首屏契约。
        # 前端必须知道 enforce：关着的时候任何入口都不该显示成"已锁定"。
        **license_summary(),
        "licenseEnforced": enforce_enabled(),
        # Local facts only: whether an account service is configured and who is signed
        # in. Live reachability is a separate probe so /api/config never waits on the NAS.
        "identity": public_identity_config(runtime),
    }


@api_router.get("/license", tags=["System"])
async def get_license():
    """本机授权状态（不含签名）；未装授权是免费档，不是错误。"""

    return license_status()


@api_router.post("/license/import", tags=["System"])
async def import_license(file: UploadFile = File(...)):
    """导入本机 license.json 文件（只写入用户配置目录，绝不进作品库）。"""

    raw = await file.read(65537)
    if len(raw) > 65536:
        raise HTTPException(status_code=400, detail="license_file_too_large")
    try:
        text = raw.decode("utf-8")
        document = json.loads(text)
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=400, detail="bad_json") from None
    if not isinstance(document, dict) or not isinstance(document.get("payload"), dict) or not isinstance(document.get("sig"), str):
        raise HTTPException(status_code=400, detail="bad_schema")

    target = license_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return license_status()


def _csrf_token(request: Request, settings: dict) -> str:
    runtime = getattr(request.app.state, "runtime", None)
    required = auth_required_in(runtime) if runtime is not None else bool(
        settings.get("authentication", {}).get("enabled", False)
    )
    if not required:
        return ""
    secret = str(getattr(request.app.state, "session_secret", "") or "")
    cookie = session_cookie_value(request.headers.get("cookie", ""))
    return csrf_token_for_cookie(secret, cookie)


def _backup_status(runtime: AppRuntime) -> dict[str, object]:
    """备份年龄与是否该备份了；读不到就如实说读不到，不假装新鲜。"""

    try:
        from ...story_backup import backup_age_seconds, backup_is_stale
        from ...story_state import StoryStateStore

        notes_root = Path(runtime.config["storage"]["notes_dir"]).expanduser().resolve()
        store = StoryStateStore(notes_root, project_id=runtime.project_id)
        age = backup_age_seconds(store, notes_root)
        return {
            "age_seconds": None if age is None else round(age, 1),
            "stale": backup_is_stale(store, notes_root),
            "max_age_seconds": 24 * 3600,
        }
    except Exception as exc:  # noqa: BLE001 - 备份状态读不到不该让 /health 500
        return {"age_seconds": None, "stale": None, "detail": type(exc).__name__}


@health_router.get("/health", tags=["System"])
async def health_check(request: Request):
    """Report liveness, story-state readiness and UI availability separately."""

    runtime: AppRuntime = request.app.state.runtime
    ready = _story_store_ready(runtime)
    if auth_required_in(runtime):
        # The gateway knows who is asking; an unauthenticated caller learns only whether
        # this engine is alive. Version and build fingerprints are deployment facts.
        return {"status": "healthy" if ready else "degraded", "alive": True, "ready": ready}
    ui = {"built": True} if _ui_index_ready(request) else {"built": False, "code": UI_NOT_BUILT}
    # 2026-11-24 审计 P2：Harness 发行物不一致时不能报 healthy —— 那是假绿。
    harness_problem = _harness_runtime_problem()
    harness = {"ok": harness_problem is None, "installed": installed_version()}
    if harness_problem is not None:
        harness["detail"] = harness_problem
    # P0-3：进程跑的不是磁盘上的代码时不许报 healthy —— 那是假绿。
    # 第一轮评审的 P0-2 就是这样被发现的（作者看到的是旧行为，而门禁全绿）。
    code = describe_process_code(_PROCESS_STARTED_AT)
    # 2026-11-28 审计 A2：备份年龄也要报。以前备份停在 20 天前也没人知道 ——
    # 作者不点「备份」就永远不备份，而 `/health` 一直说 healthy。
    backup = _backup_status(runtime)
    healthy = ready and harness_problem is None and not code["stale"]
    return {
        "status": "healthy" if healthy else "degraded",
        "app": runtime.config["app"]["name"],
        "version": runtime.config["app"]["version"],
        "alive": True,
        "ready": ready,
        "ui": ui,
        "harness": harness,
        "code": code,
        "backup": backup,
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
    if auth_required_in(runtime):
        payload = {"status": "ready" if ready else "degraded", "alive": True, "ready": ready}
        if not ready:
            return JSONResponse(status_code=503, content=payload)
        return payload
    harness_problem = _harness_runtime_problem()
    harness = {"ok": harness_problem is None, "installed": installed_version()}
    if harness_problem is not None:
        harness["detail"] = harness_problem
    code = describe_process_code(_PROCESS_STARTED_AT)
    payload = {
        "ready": ready and harness_problem is None and not code["stale"],
        "ui": {"built": _ui_index_ready(request)},
        "harness": harness,
        "code": code,
    }
    if not payload["ready"]:
        return JSONResponse(status_code=503, content=payload)
    return payload


class StorageMaintenanceRequest(BaseModel):
    project_id: str | None = None
    dry_run: bool = False
    prune_backups: bool = True
    compact_agent: bool = True
    compact_commits: bool = True
    vacuum: bool = True
    keep_backups: int | None = Field(default=None, ge=1, le=200)
    max_backup_bytes: int | None = Field(default=None, ge=0)
    keep_recent_turns_per_session: int = Field(default=3, ge=0, le=100)
    keyframe_interval: int = Field(default=20, ge=1, le=200)


@api_router.get("/system/storage-stats", tags=["System"])
async def get_storage_stats(request: Request, project_id: str | None = None):
    """Read-only report of vault storage usage across backups, agent DB, and commits."""

    from ...vault_maintenance import inspect_vault_storage

    runtime: AppRuntime = request.app.state.runtime
    resolved_project = str(project_id or runtime.project_id).strip() or runtime.project_id
    return inspect_vault_storage(runtime, project_id=resolved_project)


@api_router.post("/system/storage-maintenance", tags=["System"])
async def post_storage_maintenance(request: Request, body: StorageMaintenanceRequest):
    """Safely prune excess auto backups, compact agent runtime noise, and repack commits."""

    from ...vault_maintenance import run_vault_maintenance

    runtime: AppRuntime = request.app.state.runtime
    resolved_project = str(body.project_id or runtime.project_id).strip() or runtime.project_id
    return run_vault_maintenance(
        runtime,
        project_id=resolved_project,
        prune_backups=body.prune_backups,
        compact_agent=body.compact_agent,
        compact_commits=body.compact_commits,
        vacuum=body.vacuum,
        dry_run=body.dry_run,
        keep_backups=body.keep_backups,
        max_backup_bytes=body.max_backup_bytes,
        keep_recent_turns_per_session=body.keep_recent_turns_per_session,
        keyframe_interval=body.keyframe_interval,
    )
