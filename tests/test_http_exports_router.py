from __future__ import annotations

import ast
from pathlib import Path


def test_export_routes_live_in_a_main_independent_router():
    from backend.http.routers.exports import api_router

    assert [route.path for route in api_router.routes] == [
        "/archive",
        "/export/{note_path:path}",
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/exports.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_export_handlers_and_contract_constants():
    from backend import main
    from backend.http.routers import exports

    assert main.download_folder_archive is exports.download_folder_archive
    assert main.export_note_to_html is exports.export_note_to_html
    assert main._attachment_headers is exports._attachment_headers
    assert main.ARCHIVE_TEMP_PREFIX == exports.ARCHIVE_TEMP_PREFIX
    assert main.STORED_ARCHIVE_EXTENSIONS == exports.STORED_ARCHIVE_EXTENSIONS
