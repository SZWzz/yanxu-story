from __future__ import annotations

import ast
from pathlib import Path


def test_project_routes_live_in_a_main_independent_router():
    from backend.http.routers.projects import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/story/projects/{project_id}/onboarding", ["GET"]),
        ("/story/projects", ["GET"]),
        ("/story/projects", ["POST"]),
        ("/story/projects/{project_id}", ["DELETE"]),
        ("/story/projects/{project_id}/claim", ["POST"]),
        ("/story/projects/{project_id}/creation-guide", ["GET"]),
        ("/story/projects/{project_id}/creation-guide/actions", ["POST"]),
        ("/projects/backups/download", ["GET"]),
        ("/projects/backups/import", ["POST"]),
        ("/story/projects/{project_id}/creation-guide/operations/{operation_id}", ["GET"]),
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/projects.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)
