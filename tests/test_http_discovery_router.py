from __future__ import annotations

import ast
from pathlib import Path


def test_discovery_and_observability_routes_live_in_main_independent_router():
    from backend.http.routers.discovery import api_router

    routes = api_router.routes
    assert [route.path for route in routes] == [
        "/search",
        "/graph",
        "/plugins",
        "/plugins/inspect",
        "/plugins/install",
        "/plugins/knowledge/search",
        "/plugins/market",
        "/plugins/market/install",
        "/plugins/{plugin_name}/settings",
        "/plugins/{plugin_name}/settings",
        "/plugins/{plugin_name}",
        "/plugins/{plugin_name}/toggle",
        "/plugins/{plugin_name}/{path:path}",
        "/index/stats",
        "/stats",
    ]
    registrations = [
        (route.path, method)
        for route in routes
        for method in (route.methods or [])
    ]
    assert len(registrations) == len(set(registrations))

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/discovery.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_discovery_and_observability_handlers():
    from backend import main
    from backend.http.routers import discovery

    for name in (
        "search",
        "get_graph",
        "list_plugins",
        "toggle_plugin",
        "get_index_stats",
        "get_stats",
    ):
        assert getattr(main, name) is getattr(discovery, name)
    assert main.SEARCH_MIN_QUERY_LENGTH == discovery.SEARCH_MIN_QUERY_LENGTH
