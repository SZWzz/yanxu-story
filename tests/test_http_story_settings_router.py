from __future__ import annotations

import ast
from pathlib import Path


def test_story_settings_routes_live_in_a_main_independent_router():
    from backend.http.routers.story_settings import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/story/scaffold", ["POST"]),
        ("/story/rules", ["GET"]),
        ("/story/project", ["GET"]),
        ("/story/project", ["PUT"]),
        ("/story/model-settings", ["GET"]),
        ("/story/model-settings", ["PUT"]),
        ("/story/model-settings/models", ["POST"]),
        ("/story/ai/test", ["POST"]),
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/story_settings.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_story_settings_handlers_from_the_router():
    from backend import main
    from backend.http.routers import story_settings

    for name in (
        "scaffold_story_entry",
        "list_story_rule_documents",
        "get_story_project",
        "update_story_project",
        "get_story_model_settings",
        "update_story_model_settings",
        "list_story_model_settings_models",
        "test_story_provider",
    ):
        assert getattr(main, name) is getattr(story_settings, name)
