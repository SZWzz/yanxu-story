"""T19 第 2 步（其二）：缓存升级 —— 谁可以永久缓存，以及旧安装的服务线程怎么退场。

新前端的产物名字里带内容哈希（Vite 的 ``assets/index-<hash>.js``），这正是「永久缓存」
的前提；反过来说，页面本身必须每次复核，否则升级后的 HTML 会配着旧包跑。旧前端留下一件
更麻烦的东西：已经注册过 service worker 的浏览器在更新失败时会**继续用旧的**，而旧脚本
预缓存的正是被删掉的那套界面。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import main


@pytest.fixture()
def static_app(tmp_path):
    """The real static handler over a throwaway build output."""

    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index-AbCdEf12.js").write_text("console.log('bundle')\n", encoding="utf-8")
    (assets / "index-AbCdEf12.js.map").write_text("{}\n", encoding="utf-8")
    (assets / "weird.js").write_text("no hash in the name\n", encoding="utf-8")
    (tmp_path / "login.html").write_text("<html>login</html>\n", encoding="utf-8")

    app = FastAPI()
    app.mount("/static", main.VersionedStaticFiles(directory=tmp_path, check_dir=False), name="static")
    with TestClient(app) as client:
        # 测试要能改文件内容来验证 ETag 变化，所以把目录一起交出去。
        client.app_dir = tmp_path
        yield client


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def test_content_hashed_assets_may_be_cached_forever(static_app):
    response = static_app.get("/static/assets/index-AbCdEf12.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == main.VersionedStaticFiles.IMMUTABLE


def test_a_sourcemap_with_the_same_hashed_name_gets_the_same_rule(static_app):
    response = static_app.get("/static/assets/index-AbCdEf12.js.map")

    assert response.headers["cache-control"] == main.VersionedStaticFiles.IMMUTABLE


def test_an_unhashed_name_never_gets_the_immutable_rule(static_app):
    """没有哈希就没有「这个地址永远等于这些字节」的承诺，只能继续复核。"""

    for url in ("/static/assets/weird.js", "/static/login.html"):
        response = static_app.get(url)
        assert response.status_code == 200, url
        assert "immutable" not in response.headers.get("cache-control", ""), url


def test_a_version_query_still_works_for_older_callers(static_app):
    response = static_app.get("/static/assets/weird.js", params={"v": "0.4.0"})

    assert response.headers["cache-control"] == main.VersionedStaticFiles.IMMUTABLE


def test_the_page_itself_revalidates_every_time(client):
    """`/` 的响应头：每次都复核，命中 ETag 给 304。

    这一格量的是**构建产物**在不在（`resolve_static_root` 指向 `frontend/dist`，未构建时
    `_ui_index()` 返回 None，页面按设计给可解释的 503）。未构建树里跳过而不是判红，与本文件
    `test_the_workspace_html_names_only_assets_the_server_can_answer` 同一口径；CI 的 python job
    会先 `npm run build`，所以那一趟是真的在量响应头而不是在跳。
    """
    page = client.get("/")
    if page.status_code == 503:
        pytest.skip("frontend/dist has not been built in this working copy")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-cache"
    etag = page.headers["etag"]
    again = client.get("/", headers={"if-none-match": etag})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"


def test_sw_js_retires_an_old_registration_instead_of_404(client):
    """一个 404 会让浏览器留住旧 worker；留住的就是已经被删掉的那套界面。"""

    worker = client.get("/sw.js")

    assert worker.status_code == 200
    assert worker.headers["content-type"].startswith("application/javascript")
    assert "no-cache" in worker.headers["cache-control"]
    if not (Path(main.static_path) / "sw.js").exists():
        assert "self.registration.unregister()" in worker.text
        assert "caches.delete" in worker.text


def test_the_workspace_html_names_only_assets_the_server_can_answer(client):
    """入口 HTML 里引用的每个 /static 地址都必须真的存在 —— 假可用的来源。"""

    page = client.get("/")
    if page.status_code != 200:  # 未构建时页面本身就该给出可解释的 503
        assert page.status_code == 503
        pytest.skip("frontend/dist has not been built in this working copy")

    import re

    referenced = re.findall(r'(?:src|href)="(/static/[^"]+)"', page.text)
    assert referenced, "入口页面没有引用任何构建产物，这条门禁就没测到东西"
    for url in referenced:
        asset = client.get(url)
        assert asset.status_code == 200, url


def test_fixed_path_assets_revalidate_instead_of_downloading_again(static_app):
    """固定路径的大资源（logo、theme-boot、manifest）必须能命中 304。

    2026-11-23 第三轮审计 P1：`VersionedStaticFiles` 只给带哈希的 assets 加
    `immutable`，而 `logo.svg`（82KB）、`logo-dark.svg`（91KB）、`theme-boot.js`、
    `manifest.json` 这些**固定路径**完全没有 `Cache-Control` —— 浏览器每次刷新都
    重新下载 82KB 的 logo。

    它们不能拿 `immutable`（名字里没有内容哈希，改了地址也不变），但可以拿
    `no-cache` + `ETag`：每次发条件请求，没变就 304（几十字节），变了才重下。
    """

    (static_app.app_dir / "logo.svg").write_text("<svg>logo</svg>\n", encoding="utf-8")
    (static_app.app_dir / "theme-boot.js").write_text("document.title='x';\n", encoding="utf-8")

    for url in ("/static/logo.svg", "/static/theme-boot.js"):
        first = static_app.get(url)
        assert first.status_code == 200, url
        assert first.headers.get("cache-control") == "no-cache", (
            f"{url} 没有 Cache-Control，浏览器每次刷新都会重新下载"
        )
        etag = first.headers.get("etag")
        assert etag, f"{url} 没有 ETag，无法做条件请求"

        again = static_app.get(url, headers={"if-none-match": etag})
        assert again.status_code == 304, f"{url} 带 If-None-Match 时没有返回 304"
        assert again.content == b"", f"{url} 的 304 不该带正文"


def test_a_fixed_path_asset_that_changed_is_downloaded_again(static_app):
    """304 的前提是「字节没变」；改了内容必须给新 ETag 与 200。"""

    target = static_app.app_dir / "logo.svg"
    target.write_text("<svg>v1</svg>\n", encoding="utf-8")
    first = static_app.get("/static/logo.svg")
    etag = first.headers["etag"]

    target.write_text("<svg>v2</svg>\n", encoding="utf-8")
    again = static_app.get("/static/logo.svg", headers={"if-none-match": etag})

    assert again.status_code == 200
    assert again.headers["etag"] != etag
    assert "v2" in again.text
