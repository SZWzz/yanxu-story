from __future__ import annotations

import ast
from pathlib import Path


def test_system_routes_live_in_a_main_independent_router_group():
    from backend.http.routers.system import api_router, health_router

    api_paths = {route.path for route in api_router.routes}
    health_paths = {route.path for route in health_router.routes}

    # 2026-12-03：P1-T02 加了本机授权状态（`GET /api/license`），系统组仍是"不依赖 main"的
    # 独立 router 组；这条只钉组内形状，加端点时同步改这里。
    # 2026-12-29：新增存储空间体检与维护路由（`/system/storage-stats`、`/system/storage-maintenance`）。
    assert api_paths == {
        "/config",
        "/license",
        "/license/import",
        "/system/storage-stats",
        "/system/storage-maintenance",
    }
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
