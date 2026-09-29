from __future__ import annotations

import ast
from pathlib import Path


def test_share_routes_live_in_main_independent_routers():
    from backend.http.routers.sharing import api_router, public_router

    assert [route.path for route in api_router.routes] == [
        "/share/{note_path:path}",
        "/share/{note_path:path}",
        "/share-slug",
        "/shared-notes",
        "/share/{note_path:path}",
    ]
    assert len(public_router.routes) == 1
    assert public_router.routes[0].path == "/share/{token}"

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/sharing.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_share_handlers_from_the_router():
    from backend import main
    from backend.http.routers import sharing

    for name in (
        "create_share",
        "get_share_status",
        "check_share_slug",
        "list_shared_notes",
        "delete_share",
        "view_shared_note",
    ):
        assert getattr(main, name) is getattr(sharing, name)
