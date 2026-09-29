from __future__ import annotations

import ast
from pathlib import Path


def test_system_routes_live_in_a_main_independent_router_group():
    from backend.http.routers.system import api_router, health_router

    api_paths = {route.path for route in api_router.routes}
    health_paths = {route.path for route in health_router.routes}

    assert api_paths == {"/config"}
    assert health_paths == {"/health", "/health/live", "/health/ready"}

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/system.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]
    imports.extend(
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    )
    assert all("backend.main" not in module for module in imports)
