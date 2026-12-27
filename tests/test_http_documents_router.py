from __future__ import annotations

import ast
from pathlib import Path


def test_document_identity_routes_live_in_a_main_independent_router():
    from backend.http.routers.documents import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/documents", ['GET']),
        ("/documents/trash", ['GET']),
        ("/documents/{document_id}", ['GET']),
        ("/documents/{document_id}/content", ['PUT']),
        ("/documents/{document_id}/fingerprint", ['GET']),
        ("/documents/operations/{operation_id}", ['GET']),
        ("/documents/{document_id}/story-sync-receipts/{author_operation_id}", ['GET']),
        ("/documents/scan", ['POST']),
        ("/documents/trash", ['POST']),
        ("/documents/restore", ['POST']),
        ("/notes/import/preview", ['POST']),
        ("/notes/import/commit", ['POST']),
        ("/documents/import", ['POST']),
        ("/documents/replace", ['POST']),
        ("/documents/export", ['POST']),
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/documents.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)
