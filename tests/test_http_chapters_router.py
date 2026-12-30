from __future__ import annotations

import ast
from pathlib import Path


def test_chapter_and_semantic_routes_live_in_a_main_independent_router():
    from backend.http.routers.chapters import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/story/chapters", ["GET"]),
        ("/story/drafts/promote", ["POST"]),
        ("/story/chapters", ["POST"]),
        ("/story/chapters/{chapter_id}", ["GET"]),
        ("/story/chapters/{chapter_id}/revisions", ["GET"]),
        # 2026-12-11：版本管理页要读单条修订的正文。
        ("/story/chapters/{chapter_id}/revisions/{revision_id}", ["GET"]),
        # 2026-12-13：本章字数目标（写作面底部那一行）。
        ("/story/chapters/{chapter_id}/word-target", ["GET"]),
        ("/story/chapters/{chapter_id}/word-target", ["PUT"]),
        # 作者手动改章节状态（2026-11-25 快照更新：实际路由多了这两条）。
        ("/story/chapters/{chapter_id}/author-status", ["POST"]),
        ("/story/chapters/{chapter_id}/author-status/{operation_id}", ["GET"]),
        ("/story/chapters/{chapter_id}", ["PATCH"]),
        ("/story/chapters/summary/propose-batch", ["POST"]),
        ("/story/chapters/{chapter_id}/summary/propose", ["POST"]),
        ("/story/chapters/{chapter_id}/semantic", ["GET"]),
        ("/story/semantic/refactor/preview", ["POST"]),
        ("/story/semantic/refactor/apply", ["POST"]),
        ("/story/semantic/references", ["GET"]),
        ("/story/chapters/settlements/batch", ["POST"]),
        ("/story/chapters/{chapter_id}/settlement", ["GET"]),
        ("/story/chapters/{chapter_id}/settlement/run", ["POST"]),
        ("/story/chapters/{chapter_id}/settlement", ["PUT"]),
        ("/story/chapters/{chapter_id}/settlement/propose-canon", ["POST"]),
        ("/story/chapters/{chapter_id}/seam-review", ["POST"]),
        ("/story/chapters/{chapter_id}/blind-reader", ["POST"]),
        ("/story/chapters/{chapter_id}/blind-reader/latest", ["GET"]),
        ("/story/chapters/{chapter_id}/seam-review/latest", ["GET"]),
        # B08：本章成果投影（只读，64 KiB）。
        ("/story/chapters/{chapter_id}/workflow", ["GET"]),
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/chapters.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_chapter_handlers_from_the_router():
    from backend import main
    from backend.http.routers import chapters

    for name in (
        "list_story_chapters",
        "promote_story_draft",
        "create_story_chapter",
        "get_story_chapter",
        "list_story_chapter_revisions",
        "update_story_chapter",
        "analyze_story_chapter_semantics",
        "preview_story_semantic_refactor",
        "apply_story_semantic_refactor",
        "find_story_semantic_references",
    ):
        assert getattr(main, name) is getattr(chapters, name)
