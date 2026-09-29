from __future__ import annotations

import ast
from pathlib import Path


def test_legacy_workspace_routes_live_in_a_main_independent_router():
    from backend.http.routers.workspace import api_router

    routes = api_router.routes
    assert len(routes) == 23
    assert routes[0].path == "/folders"
    assert routes[-1].path == "/notes/{note_path:path}"
    assert all(
        route.path.startswith(("/folders", "/media", "/upload-media", "/notes", "/tags", "/templates"))
        for route in routes
    )
    registrations = [
        (route.path, method)
        for route in routes
        for method in (route.methods or [])
    ]
    assert len(registrations) == len(set(registrations))

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/workspace.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_legacy_workspace_handlers_from_the_router():
    from backend import main
    from backend.http.routers import workspace

    for name in (
        "create_new_folder",
        "upload_media",
        "move_note_endpoint",
        "list_tags",
        "list_templates",
        "list_notes",
        "get_note",
        "create_or_update_note",
        "append_to_note",
        "remove_note",
    ):
        assert getattr(main, name) is getattr(workspace, name)
