from __future__ import annotations

import ast
from pathlib import Path


def test_context_routes_live_in_a_main_independent_router():
    from backend.http.routers.context import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/story/rag/search", ["GET"]),
        ("/story/context/preview", ["POST"]),
        ("/story/rag-settings", ["GET"]),
        ("/story/rag-settings", ["PUT"]),
        ("/story/agentic-rag-settings", ["GET"]),
        ("/story/agentic-rag-settings", ["PUT"]),
        ("/story/semantic-routing-settings", ["GET"]),
        ("/story/semantic-routing-settings", ["PUT"]),
        ("/story/agentic-rag-settings/models", ["POST"]),
        ("/story/embedding-settings", ["GET"]),
        ("/story/embedding-settings", ["PUT"]),
        ("/story/local-rag-models", ["GET"]),
        ("/story/local-rag-models/runtime", ["PATCH"]),
        ("/story/local-rag-models/stop-all", ["POST"]),
        ("/story/local-rag-models/{kind}/download", ["POST"]),
        ("/story/local-rag-models/{kind}/start", ["POST"]),
        ("/story/local-rag-models/{kind}/stop", ["POST"]),
        ("/story/local-rag-models/{kind}/import", ["POST"]),
        ("/story/rag/index/status", ["GET"]),
        ("/story/rag/index/refresh", ["POST"]),
        ("/story/reranker-settings", ["GET"]),
        ("/story/reranker-settings", ["PUT"]),
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/context.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_context_handlers_from_the_context_router():
    from backend import main
    from backend.http.routers import context

    for name in (
        "search_story_rag",
        "preview_story_context",
        "get_story_rag_settings",
        "update_story_rag_settings",
        "get_story_agentic_rag_settings",
        "update_story_agentic_rag_settings",
        "list_story_agentic_rag_models",
        "get_story_embedding_settings",
        "update_story_embedding_settings",
        "get_story_reranker_settings",
        "update_story_reranker_settings",
    ):
        assert getattr(main, name) is getattr(context, name)
