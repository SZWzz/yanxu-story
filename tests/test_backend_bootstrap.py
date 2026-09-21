"""T02 / B04-01：启动与静态承载边界。

这些测试锁定一件事：后端 API 的可用性不依赖 Web 构建产物是否存在，
且 Web 未构建时必须明确报告不可用，而不是崩溃或假装就绪。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _bootstrap_env(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "NOTES_DIR": str(tmp_path / "vault"),
            "PLUGINS_DIR": str(tmp_path / "plugins"),
            "AUTHENTICATION_ENABLED": "false",
            "PYDANTIC_AI_NO_BANNER": "1",
            "STORYIDE_PROVIDER_CONFIG_FILE": str(tmp_path / "providers.json"),
            "OPENCODE_AUTH_FILE": str(tmp_path / "opencode-auth.json"),
        }
    )
    return env


def _import_backend(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", "import backend.main"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.fixture()
def main_module(tmp_path, monkeypatch):
    """导入 backend.main，把 vault 与插件目录指到临时路径。

    环境变量只在**首次**导入时生效；同一会话里若其他用例先导入过本模块，这里拿到的
    是已求值的共享模块对象，config 仍指向仓库真实的 `data/` vault —— 一旦有用例发请
    求就会打开作者的真实数据库。所以导入后必须再把 config 字典本身改指临时路径。
    """
    monkeypatch.setenv("NOTES_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setenv("AUTHENTICATION_ENABLED", "false")
    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    import backend.main as module

    monkeypatch.setitem(module.config["storage"], "notes_dir", str(tmp_path / "vault"))
    monkeypatch.setitem(module.config["storage"], "plugins_dir", str(tmp_path / "plugins"))

    return module


@pytest.fixture()
def static_root(main_module, tmp_path, monkeypatch):
    root = tmp_path / "web-root"
    monkeypatch.setattr(main_module, "static_path", root)
    return root


def _client(module):
    from fastapi.testclient import TestClient

    # 不作为上下文管理器使用：跳过 lifespan，避免唤醒真实排队中的 Agent 尝试。
    return TestClient(module.app)


def test_import_succeeds_without_built_frontend(tmp_path):
    """backend.main 的导入不得依赖构建产物是否存在。

    这里用子进程而不是 in-process import：模块只在首次导入时求值 ``static_path``
    与挂载。「未构建」的具体响应由下面几项用临时 static_path 逐例固定，本项只保证
    进程起得来 —— 挂载容错与产物在不在无关，所以不再断言仓库里必须没有前端。
    """
    result = _import_backend(_bootstrap_env(tmp_path))

    assert "does not exist" not in result.stderr, result.stderr[-2000:]
    assert result.returncode == 0, result.stderr[-2000:]


def test_import_does_not_create_vault(tmp_path):
    """正文 vault 的创建属于生命周期，不属于导入。

    plugins 目录不在本用例范围内：PluginManager 必须在导入期构造（插件路由在
    ``api_router.include_router(plugin_manager.build_router())`` 注册），其
    ``load_plugins()`` 会顺带建目录并写入示例插件。把插件加载移出导入等于搬迁
    路由，超出 B04-01 “不要在第一步移动所有路由”的边界，另列任务处理。
    """
    env = _bootstrap_env(tmp_path)
    result = _import_backend(env)
    assert result.returncode == 0, result.stderr[-2000:]

    assert not (tmp_path / "vault").exists()


def test_startup_creates_configured_vault(tmp_path, monkeypatch):
    """生命周期启动后才创建 vault，且用的是解析后的配置而不是硬编码路径。"""
    monkeypatch.setenv("NOTES_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setenv("AUTHENTICATION_ENABLED", "false")
    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    import backend.main as module

    # The env vars only reach a module that has not been imported yet, and pytest
    # gives no such guarantee: without this the config keeps pointing at the real
    # `data/` vault, and starting the app under test opens the author's database.
    monkeypatch.setitem(module.config["storage"], "notes_dir", str(tmp_path / "vault"))
    monkeypatch.setitem(module.config["storage"], "plugins_dir", str(tmp_path / "plugins"))

    async def _noop_start(*_args, **_kwargs):
        return None

    monkeypatch.setattr(module, "_start_story_agents", _noop_start)

    from fastapi.testclient import TestClient

    with TestClient(module.app):
        pass

    assert Path(module.config["storage"]["notes_dir"]).is_dir()
    assert (tmp_path / "vault").is_dir()


def test_root_reports_ui_not_built(main_module, static_root):
    """未构建时 / 必须是明确的 503 + ui_not_built，而不是 500 或假页面。"""
    assert not (static_root / "index.html").exists()

    response = _client(main_module).get("/")

    assert response.status_code == 503, response.text[:500]
    assert response.json()["code"] == "ui_not_built"


def test_non_api_page_route_also_reports_ui_not_built(main_module, static_root):
    """SPA 直达路径同样不得抛出未捕获异常。"""
    response = _client(main_module).get("/some/folder/note")

    assert response.status_code == 503
    assert response.json()["code"] == "ui_not_built"


def test_root_serves_built_index_with_placeholders_replaced(main_module, static_root):
    """前端构建产物存在时，返回真实页面并保留占位替换语义。"""
    static_root.mkdir(parents=True, exist_ok=True)
    (static_root / "index.html").write_text(
        "<html><body><h1>__APP_NAME__</h1><script src=\"/static/app.js?v=__APP_VERSION__\"></script></body></html>",
        encoding="utf-8",
    )

    response = _client(main_module).get("/")

    assert response.status_code == 200, response.text[:500]
    assert "__APP_NAME__" not in response.text
    assert "__APP_VERSION__" not in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_static_asset_requests_answer_404_not_500_when_unbuilt(main_module):
    """/static 绑定导入期目录，无法逐例改指；这里锁定的是“未构建时不崩”。

    构建产物存在时的真实资源服务由 T03 的最小前端产出后再测，本任务不假装覆盖。
    """
    response = _client(main_module).get("/static/definitely-not-built.js")

    assert response.status_code == 404, response.text[:300]


def test_health_keeps_api_healthy_when_ui_missing(main_module, static_root):
    """UI 缺失不能把健康检查整体判死：Docker 健康检查依赖 /health 返回 2xx。"""
    response = _client(main_module).get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ui"]["built"] is False
    assert payload["ui"]["code"] == "ui_not_built"
    assert payload["alive"] is True
    assert payload["ready"] is True


def test_health_advertises_ui_when_built(main_module, static_root):
    static_root.mkdir(parents=True, exist_ok=True)
    (static_root / "index.html").write_text("<html></html>", encoding="utf-8")

    payload = _client(main_module).get("/health").json()

    assert payload["ui"]["built"] is True


def test_liveness_and_readiness_are_separate_endpoints(main_module):
    client = _client(main_module)

    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200


def test_repeated_startup_is_safe(main_module, monkeypatch):
    """重复初始化不得叠加副作用或报错。"""
    from fastapi.testclient import TestClient

    async def _noop_start(*_args, **_kwargs):
        return None

    monkeypatch.setattr(main_module, "_start_story_agents", _noop_start)

    for _ in range(2):
        with TestClient(main_module.app):
            pass


def test_login_page_reports_ui_not_built(main_module, static_root, monkeypatch):
    """认证开启但构建产物缺失时，登录页必须明确不可用而不是 500。"""
    monkeypatch.setattr(main_module, "auth_enabled", lambda: True)

    response = _client(main_module).get("/login")

    assert response.status_code == 503, response.text[:300]
    assert response.json()["code"] == "ui_not_built"


def test_login_page_still_redirects_when_auth_disabled(main_module, static_root, monkeypatch):
    monkeypatch.setattr(main_module, "auth_enabled", lambda: False)

    response = _client(main_module).get("/login", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_production_static_root_is_the_build_output_not_the_source_dir(tmp_path):
    """后端只能消费 Vite 构建产物，绝不能把未构建源码当页面发出去。

    Vite 的源 ``frontend/index.html`` 用 ``<script type="module"
    src="/src/main.tsx">``。如果它成为生产静态根，``/`` 会返回 200 且 HTML 看着
    像正常页面，而浏览器随后 404 掉 /src/main.tsx —— 这正是“假装 Web 可用”。
    """
    import backend.main as module

    source = tmp_path / "frontend"
    source.mkdir()
    (source / "index.html").write_text(
        '<html><head><script type="module" src="/src/main.tsx"></script></head></html>',
        encoding="utf-8",
    )

    assert module.resolve_static_root(tmp_path) == source / "dist"


def test_production_static_root_stays_build_output_when_built(tmp_path):
    import backend.main as module

    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")

    assert module.resolve_static_root(tmp_path) == dist


def test_repo_static_root_points_at_frontend_dist(main_module):
    assert main_module.static_path == REPO_ROOT / "frontend" / "dist"


def test_bootstrap_probe_payloads_have_no_secrets(main_module, static_root):
    payload = _client(main_module).get("/health").json()

    assert "password" not in json.dumps(payload).lower()
