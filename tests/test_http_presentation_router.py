from __future__ import annotations

import ast
from pathlib import Path


def test_presentation_routes_have_explicit_public_and_protected_groups():
    from backend.http.routers.presentation import api_router, public_router

    assert [(route.path, sorted(route.methods or [])) for route in public_router.routes] == [
        ("/api/themes/{theme_id}", ["GET"]),
        ("/api/locales", ["GET"]),
        ("/api/locales/{locale_code}", ["GET"]),
    ]
    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/themes", ["GET"]),
    ]
    assert all(not route.dependencies for route in public_router.routes)
    assert api_router.dependencies

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/presentation.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)
