"""Search, graph, plugin and observability HTTP routes."""

from __future__ import annotations

import base64
import posixpath
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from ... import note_index
from ...bootstrap.runtime import current_runtime
from ...http.errors import safe_error_message, workflow_http_error
from ...http.rate_limits import rate_limit
from ...plugin_environment import PluginEnvironmentError
from ...plugin_host import get_plugin_manager
from ...plugin_packages import (
    MAX_PACKAGE_BYTES,
    PluginPackageError,
    VerifiedPackage,
    verify_package,
)
from ...plugin_sandbox.confinement import SandboxUnavailable, require_runtime
from ...plugin_trust import PluginTrustError
from ...plugins import PluginManager, PluginRouteError, PluginToolError
from ...project_context import notes_dir_for_runtime, story_store_for_runtime
from ...story_knowledge import build_unified_graph
from ...story_state import StoryStateError
from ...utils import ensure_index_built, get_templates, paginate, search_notes

api_router = APIRouter()

# Shortest query the search endpoint will act on. A single character matches
# most of a vault and cannot use the search index, so answering it means reading
# every note for a result nobody wants. Mirrored by SEARCH_MIN_QUERY_LENGTH in
# frontend/app.js, which stops sending those queries in the first place.
SEARCH_MIN_QUERY_LENGTH = 2


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def get_story_store(project_id: str | None = None):
    return story_store_for_runtime(current_runtime(), project_id)


def _runtime_project_id() -> str:
    return current_runtime().project_id


@api_router.get("/search", tags=["Search"])
async def search(
    q: str,
    limit: Optional[int] = None,
    offset: int = 0,
    project_id: str | None = None,
):
    """Search notes by content with optional pagination."""
    try:
        if not current_runtime().config["search"]["enabled"]:
            raise HTTPException(status_code=403, detail="Search is disabled")

        if not q or not q.strip():
            return {
                "results": [],
                "query": q,
                "message": "No search term provided",
            }

        # A plugin can still answer a short trigger of its own without causing
        # the core search path to scan the vault.
        if len(q.strip()) < SEARCH_MIN_QUERY_LENGTH:
            results = []
        else:
            results = search_notes(get_project_notes_dir(project_id), q)

        hooked = get_plugin_manager().dispatch(
            "on_search", query=q, results=results,
            notes_dir=get_project_notes_dir(project_id),
            project_id=project_id or current_runtime().project_id,
        )
        plugin_replaced = hooked is not results
        results = hooked

        # Core results are sorted by path so pagination is reproducible between
        # requests. A plugin-provided list retains the plugin's chosen order.
        paginated = paginate(
            items=results,
            limit=limit,
            offset=offset,
            sort_key=None if plugin_replaced else (lambda item: item.get("path", "").lower()),
        )
        response = {"results": paginated.items, "query": q}
        if limit is not None:
            response["pagination"] = paginated.to_dict()
        return response
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=safe_error_message(exc, "Search failed"))


@api_router.get("/graph", tags=["Graph"])
async def get_graph(
    project_id: str | None = None,
    view: str = "documents",
    node_types: str = "",
    edge_types: str = "",
    tag: str = "",
    root: str = "",
    depth: int = 1,
    q: str = "",
    limit: int = 500,
):
    """Return the selected project graph, preserving the document view shape."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        return build_unified_graph(
            get_project_notes_dir(resolved_project_id),
            get_story_store(resolved_project_id),
            view=view,
            node_types=[item for item in node_types.split(",") if item.strip()],
            edge_types=[item for item in edge_types.split(",") if item.strip()],
            tag=tag or None,
            root=root or None,
            depth=depth,
            query=q,
            limit=limit,
        )
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=safe_error_message(exc, "Failed to generate graph data"),
        )


@api_router.get("/plugins", tags=["Plugins"])
async def list_plugins():
    """List installed signed plugins with status, permissions and publisher fingerprint."""
    from ...plugin_sandbox.confinement import sandbox_availability

    return {
        "plugins": get_plugin_manager().list_plugins(),
        **sandbox_availability(),
    }


async def _read_plugin_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_PACKAGE_BYTES + 1)
    if len(data) > MAX_PACKAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail={"code": "too_large", "message": "插件包超过 20 MB"},
        )
    return data


def _package_error(exc: PluginPackageError) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})


def _publisher_trusted(manager: PluginManager, verified: VerifiedPackage, trust: bool = False) -> bool:
    store = manager.trust_store
    try:
        if store.is_trusted(verified.fingerprint, verified.public_key_b64):
            return True
        if trust:
            store.trust(fingerprint=verified.fingerprint, publisher=verified.manifest.publisher,
                        public_key=verified.public_key_b64)
        return trust
    except PluginTrustError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc


@api_router.post("/plugins/inspect", tags=["Plugins"])
@rate_limit("20/minute")
async def inspect_plugin(request: Request, file: UploadFile = File(...)):
    """Verify a package before installing: publisher, fingerprint, permissions."""
    try:
        verified = verify_package(await _read_plugin_upload(file))
    except PluginPackageError as exc:
        raise _package_error(exc) from exc
    manager = get_plugin_manager()
    return {
        "manifest": verified.manifest.as_dict(),
        "fingerprint": verified.fingerprint,
        "public_key": verified.public_key_b64,
        "trusted": _publisher_trusted(manager, verified),
        "archive_sha256": verified.archive_sha256,
    }


@api_router.post("/plugins/install", tags=["Plugins"])
@rate_limit("10/minute")
async def install_plugin(
    request: Request,
    file: UploadFile = File(...),
    fingerprint: str = Form(...),
    trust: bool = Form(False),
    archive_sha256: str | None = Form(None),
):
    """Install a verified package, pinning a new publisher key only on explicit trust."""
    try:
        verified = verify_package(await _read_plugin_upload(file))
    except PluginPackageError as exc:
        raise _package_error(exc) from exc
    if fingerprint != verified.fingerprint:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "fingerprint_mismatch",
                "message": "安装确认的指纹与包内签名不一致，请重新选择文件",
            },
        )

    if archive_sha256 is not None and archive_sha256 != verified.archive_sha256:
        raise HTTPException(status_code=409, detail={
            "code": "package_mismatch", "message": "插件包与确认时不一致，请重新选择文件。",
        })
    manager = get_plugin_manager()
    if manager.get(verified.manifest.id) is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "already_installed", "message": "这个插件已经安装；先卸载再安装新版本"},
        )
    try:
        require_runtime(declarative=verified.manifest.is_declarative)
    except SandboxUnavailable as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
    if not await run_in_threadpool(_publisher_trusted, manager, verified, trust):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "untrusted_publisher",
                "message": "发布者尚未被信任",
                "publisher": verified.manifest.publisher,
                "fingerprint": verified.fingerprint,
                "public_key": verified.public_key_b64,
            },
        )

    try:
        described = await run_in_threadpool(manager.install_verified, verified)
    except PluginPackageError as exc:
        raise _package_error(exc) from exc
    except PluginEnvironmentError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "environment_failed", "message": str(exc)}
        ) from exc
    except PluginToolError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail={"code": "install_io_error", "message": "写入插件失败，请检查目录权限和磁盘空间。"}
        ) from exc
    return {"installed": described, "plugins": manager.list_plugins()}


@api_router.get("/plugins/knowledge/search", tags=["Plugins"])
async def search_plugin_knowledge(
    q: str = "", max_tokens: int = 2000, plugin_id: str | None = None
):
    """Read-only bounded search over enabled plugins' mounted knowledge files."""
    try:
        return get_plugin_manager().search_knowledge(
            q, max_tokens=max_tokens, plugin_id=plugin_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_arguments", "message": str(exc)}) from exc


@api_router.get("/plugins/market")
async def marketplace_catalog():
    from ...plugin_market import MarketplaceError, fetch_catalog

    runtime = current_runtime()
    try:
        catalog = await run_in_threadpool(fetch_catalog, runtime)
    except MarketplaceError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": str(exc), **({"extra": exc.detail} if exc.detail else {})},
        ) from exc
    manager = get_plugin_manager()
    rows = []
    for plugin in catalog["plugins"]:
        installed = manager.get(str(plugin.get("id") or ""))
        rows.append({
            **plugin,
            "installed": installed is not None,
            "installed_version": installed.manifest.version if installed else None,
            "enabled": installed.enabled if installed else None,
        })
    return {
        "revision": catalog["revision"],
        "generated_at": catalog["generated_at"],
        "cached": catalog.get("cached", False),
        "cached_at": catalog.get("cached_at", ""),
        "plugins": rows,
    }


@api_router.post("/plugins/market/install")
async def marketplace_install(payload: dict = Body(...)):
    from ...plugin_market import MarketplaceError, install

    plugin_id = str(payload.get("id") or "").strip()
    version = payload.get("version")
    trust = payload.get("trust") is True
    if not plugin_id:
        raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "id is required"})
    try:
        installed = await run_in_threadpool(
            install, current_runtime(), plugin_id,
            str(version) if version is not None else None,
            trust=trust,
            fingerprint=str(payload.get("fingerprint") or ""),
            archive_sha256=str(payload.get("archive_sha256") or ""),
        )
    except MarketplaceError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": str(exc), **({"extra": exc.detail} if exc.detail else {})},
        ) from exc
    return {"installed": installed, "plugins": get_plugin_manager().list_plugins()}


@api_router.get("/plugins/{plugin_name}/settings")
async def get_plugin_settings(plugin_name: str):
    try:
        values = get_plugin_manager().get_settings(plugin_name)
    except PluginToolError as exc:
        status = 404 if exc.code == "plugin_not_found" else 400
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)}) from exc
    plugin = get_plugin_manager().get(plugin_name)
    return {
        "values": values,
        "schema": plugin.manifest.settings_schema if plugin else None,
    }


@api_router.put("/plugins/{plugin_name}/settings")
async def put_plugin_settings(plugin_name: str, values: dict = Body(...)):
    try:
        saved = get_plugin_manager().save_settings(plugin_name, values)
    except PluginToolError as exc:
        status = 404 if exc.code == "plugin_not_found" else 400
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)}) from exc
    return {"values": saved}


@api_router.delete("/plugins/{plugin_name}", tags=["Plugins"])
@rate_limit("10/minute")
async def uninstall_plugin(request: Request, plugin_name: str):
    """Stop and remove an installed plugin (package and its private storage)."""
    manager = get_plugin_manager()
    try:
        manager.uninstall(plugin_name)
    except PluginToolError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "plugin_not_found", "message": f"插件 {plugin_name} 不存在"},
        ) from exc
    return {"success": True, "plugin": plugin_name, "plugins": manager.list_plugins()}


@api_router.post("/plugins/{plugin_name}/toggle", tags=["Plugins"])
@rate_limit("10/minute")
async def toggle_plugin(request: Request, plugin_name: str, enabled: dict):
    """Enable or disable a plugin."""
    manager = get_plugin_manager()
    is_enabled = enabled.get("enabled")
    if not isinstance(is_enabled, bool):
        raise HTTPException(status_code=400, detail={"code": "invalid_switch", "message": "请明确选择启用或停用。"})
    try:
        if is_enabled and (plugin := manager.get(plugin_name)) is not None:
            require_runtime(declarative=plugin.manifest.is_declarative)
        described = await run_in_threadpool(
            manager.enable_plugin if is_enabled else manager.disable_plugin, plugin_name,
        )
    except (PluginToolError, SandboxUnavailable) as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "plugin_not_found", "message": f"插件 {plugin_name} 不存在"},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=safe_error_message(exc, "Failed to toggle plugin"),
        ) from exc
    return {
        "success": True,
        "plugin": plugin_name,
        "enabled": described["enabled"],
        "status": described["status"],
        "error": described["error"],
    }


# Keep this proxy after the static /plugins routes: FastAPI matches in declaration order,
# so /plugins/{id}/toggle must win before the catch-all.
@api_router.api_route(
    "/plugins/{plugin_name}/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    tags=["Plugins"],
    include_in_schema=False,
)
@rate_limit("120/minute")
async def plugin_http(plugin_name: str, path: str, request: Request):
    """Proxy a request to the plugin's own HTTP routes inside its sandboxed process."""
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_PACKAGE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail={"code": "too_large", "message": "请求体过大"},
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "invalid_length", "message": "Invalid Content-Length"}) from exc
    chunks: list[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_PACKAGE_BYTES:
            raise HTTPException(
                status_code=413,
                detail={"code": "too_large", "message": "请求体过大"},
            )
        chunks.append(chunk)
    body = b"".join(chunks)

    raw_path = path.lstrip("/")
    normalized_path = posixpath.normpath("/" + raw_path).lstrip("/") if raw_path else ""
    if normalized_path == "." or normalized_path == ".." or normalized_path.startswith("../"):
        raise HTTPException(status_code=400, detail={"code": "invalid_path", "message": "Invalid plugin path"})

    headers = {
        key.lower(): value
        for key, value in request.headers.items()
        if key.lower() in {"content-type", "accept", "accept-language"}
    }
    project_id = request.query_params.get("project_id")
    try:
        result = await run_in_threadpool(
            lambda: get_plugin_manager().route(
                plugin_name,
                method=request.method,
                path="/" + normalized_path if normalized_path else "/",
                query=request.url.query,
                headers=headers,
                body=body,
                notes_dir=get_project_notes_dir(project_id) if project_id else None,
                project_id=project_id,
            )
        )
    except PluginRouteError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    # Strict allowlist: never let plugins inject Set-Cookie, Location, CORS, or CSP overrides.
    response_headers = {
        key.lower(): value
        for key, value in (result.get("headers") or {}).items()
        if key.lower() in {"content-type", "etag", "vary"}
    }
    response_headers["x-content-type-options"] = "nosniff"
    content_type = response_headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if normalized_path.startswith("pages/"):
        # Sandboxed opaque-origin iframe: inline script allowed, no same-origin access,
        # no network, no external assets, and no escaping host frame ancestry.
        response_headers["content-security-policy"] = (
            "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; img-src data:; connect-src 'none'; frame-ancestors 'self'"
        )
        response_headers["cache-control"] = "no-store"
    else:
        response_headers["content-security-policy"] = "default-src 'none'; sandbox"
        if content_type in {
            "text/html",
            "application/xhtml+xml",
            "image/svg+xml",
            "text/xml",
            "application/xml",
        }:
            response_headers["content-disposition"] = "attachment"
            response_headers["content-type"] = "application/octet-stream"
            response_headers["cache-control"] = "no-store"
    return Response(
        content=base64.b64decode(result.get("body") or ""),
        status_code=int(result.get("status", 502)),
        headers=response_headers,
    )


@api_router.get("/index/stats", tags=["System"])
async def get_index_stats(project_id: str | None = None):
    """Return local index counters for one project's notes directory."""
    return note_index.stats(get_project_notes_dir(project_id))


@api_router.get("/stats", tags=["Stats"])
@rate_limit("30/minute")
async def get_stats(request: Request, project_id: str | None = None):
    """Return dashboard counts from the selected project's local index."""
    try:
        notes_dir = get_project_notes_dir(project_id)
        ensure_index_built(notes_dir)
        summary = note_index.summary(notes_dir)

        templates_count = len(get_templates(notes_dir))
        enabled_plugins = sum(1 for plugin in get_plugin_manager().list_plugins() if plugin['enabled'])

        version = "unknown"
        version_file = Path(__file__).resolve().parents[3] / "VERSION"
        if version_file.exists():
            version = version_file.read_text(encoding="utf-8").strip()

        return {
            "notes_count": summary["notes_count"],
            "folders_count": summary["folders_count"],
            "tags_count": summary["tags_count"],
            "templates_count": templates_count,
            "media_count": summary["media_count"],
            "total_size_bytes": summary["total_size_bytes"],
            "last_modified": summary["last_modified"],
            "plugins_enabled": enabled_plugins,
            "version": version,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=safe_error_message(exc, "Failed to get stats"))
