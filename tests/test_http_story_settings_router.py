from __future__ import annotations

import ast
import asyncio
from pathlib import Path


def test_story_settings_routes_live_in_a_main_independent_router():
    from backend.http.routers.story_settings import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/story/scaffold", ['POST']),
        ("/story/rules", ['GET']),
        ("/story/project", ['GET']),
        ("/story/project", ['PUT']),
        ("/story/model-settings", ['GET']),
        ("/story/model-settings", ['PUT']),
        ("/story/web-search-settings", ['GET']),
        ("/story/web-search-settings", ['PUT']),
        ("/story/model-settings/providers", ['GET']),
        ("/story/model-settings/models", ['POST']),
        ("/story/ai/test", ['POST']),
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
        "list_story_model_settings_providers",
        "list_story_model_settings_models",
        "test_story_provider",
    ):
        assert getattr(main, name) is getattr(story_settings, name)


def test_provider_options_route_returns_safe_profile_defaults(monkeypatch):
    from backend.http.routers import story_settings

    options = [
        {
            "id": "deepseek",
            "label": "DeepSeek",
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-v4-flash",
        },
        {"id": "offline", "label": "离线", "base_url": "", "model": ""},
    ]
    monkeypatch.setattr(story_settings, "list_provider_options", lambda: options)

    assert asyncio.run(story_settings.list_story_model_settings_providers()) == {"providers": options}


def test_connection_test_route_forwards_unsaved_provider_configuration(monkeypatch):
    from types import SimpleNamespace

    from backend.http.routers import story_settings

    store = object()
    monkeypatch.setattr(
        story_settings,
        "get_project_context",
        lambda _project_id: SimpleNamespace(story_store=store),
    )
    captured = {}

    def fake_test_provider(actual_store, request, **kwargs):
        captured.update(store=actual_store, request=request, kwargs=kwargs)
        return {"status": "succeeded", "provider": "command-code"}

    monkeypatch.setattr(story_settings, "run_provider_test", fake_test_provider)
    body = {
        "task": "chapter_direction",
        "prompt": "连接测试",
        "output_mode": "text",
        "provider": "command-code",
        "base_url": "https://api.commandcode.ai/provider/v1",
        "model": "deepseek/deepseek-v4-flash",
        "api_key": "cmd-draft-key",
        "reasoning_effort": "none",
    }

    result = asyncio.run(story_settings.test_story_provider(body, project_id="alpha"))

    assert result == {"status": "succeeded", "provider": "command-code"}
    assert captured["store"] is store
    assert captured["kwargs"]["settings_override"] == {
        "provider": "command-code",
        "base_url": "https://api.commandcode.ai/provider/v1",
        "model": "deepseek/deepseek-v4-flash",
        "api_key": "cmd-draft-key",
        "reasoning_effort": "none",
    }
