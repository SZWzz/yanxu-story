"""Search, graph, plugin and observability HTTP routes."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

from ... import note_index
from ...bootstrap.runtime import current_runtime
from ...http.errors import safe_error_message, workflow_http_error
from ...http.rate_limits import rate_limit
from ...plugin_host import get_plugin_manager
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

        hooked = get_plugin_manager().dispatch("on_search", query=q, results=results)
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
    """List all available plugins."""
    return {"plugins": get_plugin_manager().list_plugins()}


@api_router.post("/plugins/{plugin_name}/toggle", tags=["Plugins"])
@rate_limit("10/minute")
async def toggle_plugin(request: Request, plugin_name: str, enabled: dict):
    """Enable or disable a plugin."""
    try:
        is_enabled = enabled.get("enabled", False)
        if is_enabled:
            get_plugin_manager().enable_plugin(plugin_name)
        else:
            get_plugin_manager().disable_plugin(plugin_name)

        return {"success": True, "plugin": plugin_name, "enabled": is_enabled}
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=safe_error_message(exc, "Failed to toggle plugin"),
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
        enabled_plugins = sum(1 for plugin in get_plugin_manager().plugins.values() if plugin.enabled)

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
