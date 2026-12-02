from __future__ import annotations

import ast
from pathlib import Path


def test_page_route_families_are_split_and_main_independent():
    from backend.http.routers import pages

    assert [route.path for route in pages.pwa_router.routes] == ["/manifest.json", "/sw.js"]
    assert [route.path for route in pages.auth_router.routes] == [
        "/login",
        "/login",
        "/register",
        "/logout",
        "/logout",
    ]
    assert [route.path for route in pages.pages_router.routes] == ["/{full_path:path}"]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/pages.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_page_hosts_and_compatibility_helpers():
    from backend import main
    from backend.http.routers import pages

    assert main.pwa_assets_router is pages.pwa_router
    assert main.auth_pages_router is pages.auth_router
    assert main.pages_router is pages.pages_router
    for name in (
        "pwa_manifest",
        "service_worker",
        "login_page",
        "login",
        "logout_get_not_allowed",
        "logout",
        "catch_all",
    ):
        assert getattr(main, name) is getattr(pages, name)
    assert main.VersionedStaticFiles is pages.VersionedStaticFiles


def test_unknown_api_path_is_not_served_as_an_spa_page(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend import main
    from backend.http.rate_limits import create_limiter
    from backend.http.routers.pages import pages_router

    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    app = FastAPI()
    app.state.limiter = create_limiter(enabled=False)
    app.include_router(pages_router)

    with TestClient(app) as client:
        response = client.get("/api/route-that-does-not-exist")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}
