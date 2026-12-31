"""T02 / B04-01：启动与静态承载边界。

这些测试锁定一件事：后端 API 的可用性不依赖 Web 构建产物是否存在，
且 Web 未构建时必须明确报告不可用，而不是崩溃或假装就绪。
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]
# 只在这份临时 dist-info 里出现的版本号：万一读到了别的发行物（仓库 venv 里那份
# editable 安装），断言会立刻看出来，而不是碰巧对上。
INSTALLED_PROOF_VERSION = "9.9.9+installedlayout"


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
    return _run_child(env, REPO_ROOT, "import backend.main")


def _run_child(env: dict[str, str], cwd: Path, code: str) -> subprocess.CompletedProcess[str]:
    return run_python_child(["-c", code], cwd=cwd, env=env, timeout=180)


def _installed_layout(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """造出「wheel 装好之后」的目录形状：包旁边没有仓库根，版本号只住在 dist-info 里。

    不在单测里跑真的 `pip wheel` + 新环境（那要装整套依赖，跑不动）。这里把 `backend/`
    复制进临时 site-packages，再写一份只带版本元数据的 dist-info —— 两种形状要固定的是
    同一件事：**导入与启动不得借源码路径、不得依赖仓库根那两个文件**（计划 §8「在仓库外的
    干净环境安装启动验证」）。真 wheel 的那一步在 P10 的打包证明脚本里跑。
    """
    site = tmp_path / "site-packages"
    site.mkdir()
    shutil.copytree(REPO_ROOT / "backend", site / "backend", ignore=shutil.ignore_patterns("__pycache__"))
    dist_info = site / f"storyide-{INSTALLED_PROOF_VERSION}.dist-info"
    dist_info.mkdir()
    dist_info.joinpath("METADATA").write_text(
        f"Metadata-Version: 2.1\nName: storyide\nVersion: {INSTALLED_PROOF_VERSION}\n",
        encoding="utf-8",
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    env = _bootstrap_env(tmp_path)
    env["PYTHONPATH"] = str(site)
    env.pop("STORYIDE_CONFIG_FILE", None)
    return site, elsewhere, env


def _print_layout_identity(code: str = "import backend.main as m") -> str:
    return (
        f"{code}\n"
        "print('MODULE=' + m.__file__)\n"
        "print('VERSION=' + m.config['app']['version'])\n"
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
    # System health routes resolve the built UI through the owning app state;
    # keep the module-level serving path and app-local readiness path aligned.
    monkeypatch.setitem(main_module.app.state._state, "static_root", root)
    return root


def _client(module):
    from fastapi.testclient import TestClient

    # 不作为上下文管理器使用：跳过 lifespan，避免唤醒真实排队中的 Agent 尝试。
    return TestClient(module.app)


@pytest.mark.parametrize("installed", ["0.5.99a2", None])
def test_config_reports_installed_harness_metadata_not_the_required_pin(
    main_module, monkeypatch, tmp_path, installed
):
    import importlib.metadata
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main_module.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(
        main_module.app.state.runtime,
        "project_contexts",
        ProjectContextRegistry(default_project_id=main_module._story_project_id),
    )
    original = importlib.metadata.version

    def version(distribution):
        if distribution != "yanxu-harness":
            return original(distribution)
        if installed is None:
            raise importlib.metadata.PackageNotFoundError(distribution)
        return installed

    monkeypatch.setattr(importlib.metadata, "version", version)
    response = _client(main_module).get("/api/config")
    assert response.status_code == 200
    assert response.json()["harnessVersion"] == installed
    assert response.json()["version"] == main_module.config["app"]["version"]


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
    """Vault and plugin discovery belong to app startup, not module import."""
    env = _bootstrap_env(tmp_path)
    result = _import_backend(env)
    assert result.returncode == 0, result.stderr[-2000:]

    assert not (tmp_path / "vault").exists()
    assert not (tmp_path / "plugins").exists()


def test_import_from_installed_layout_reads_its_own_config_and_metadata_version(tmp_path):
    """计划 §8「仓库外的干净环境安装启动验证」那一格：装好的包不得回头找仓库根。

    仓库根的两个文件在发行物里都不存在（`config.yaml` 是运维改的部署配置，`VERSION` 只
    在构建时用来定版本号），所以这里固定三件事：导入的是复制出去的那份、配置由
    `STORYIDE_CONFIG_FILE` 指到哪儿就读哪儿、版本号在没有 VERSION 文件时来自发行元数据。
    """
    site, elsewhere, env = _installed_layout(tmp_path)
    # 配置故意放在工作目录之外：否则「env 变量指得到」和「工作目录找得到」这两条路分不清。
    conf = tmp_path / "conf"
    conf.mkdir()
    config = conf / "config.yaml"
    config.write_text((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    env["STORYIDE_CONFIG_FILE"] = str(config)

    result = _run_child(env, elsewhere, _print_layout_identity())

    assert result.returncode == 0, result.stderr[-3000:]
    assert f"MODULE={site / 'backend' / 'main.py'}" in result.stdout, result.stdout
    assert f"VERSION={INSTALLED_PROOF_VERSION}" in result.stdout, result.stdout


def test_installed_layout_reads_the_config_sitting_in_the_working_directory(tmp_path):
    """不给 env 变量也算：装好之后最常见的跑法就是 `cd 部署目录 && uvicorn backend.main:app`。"""
    site, elsewhere, env = _installed_layout(tmp_path)
    (elsewhere / "config.yaml").write_text(
        (REPO_ROOT / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    result = _run_child(env, elsewhere, _print_layout_identity())

    assert result.returncode == 0, result.stderr[-3000:]
    assert f"MODULE={site / 'backend' / 'main.py'}" in result.stdout, result.stdout


def test_installed_layout_serves_the_api_from_the_copy(tmp_path):
    """不是「导入不报错」就算启动：装好的那份要真的答一个 API 请求。

    与 `test_import_succeeds_without_built_frontend` 同理用子进程，且不进上下文管理器：
    跳过 lifespan，不去唤醒真实排队中的 Agent 尝试。
    """
    site, elsewhere, env = _installed_layout(tmp_path)
    config = elsewhere / "config.yaml"
    config.write_text((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    env["STORYIDE_CONFIG_FILE"] = str(config)

    result = _run_child(
        env,
        elsewhere,
        "import backend.main as m\n"
        "from fastapi.testclient import TestClient\n"
        "print('MODULE=' + m.__file__)\n"
        "print('STATUS=' + str(TestClient(m.app).get('/health').status_code))\n",
    )

    assert result.returncode == 0, result.stderr[-3000:]
    assert f"MODULE={site / 'backend' / 'main.py'}" in result.stdout, result.stdout
    assert "STATUS=200" in result.stdout, result.stdout


def test_installed_layout_without_any_config_names_every_place_it_looked(tmp_path):
    """找不到配置也要说清去哪放：只报一个 FileNotFoundError 的路径等于让运维猜。"""
    site, elsewhere, env = _installed_layout(tmp_path)

    result = _run_child(env, elsewhere, "import backend.main")

    assert result.returncode != 0
    assert "STORYIDE_CONFIG_FILE" in result.stderr, result.stderr[-3000:]
    assert str(site / "config.yaml") in result.stderr, result.stderr[-3000:]
    assert str(elsewhere / "config.yaml") in result.stderr, result.stderr[-3000:]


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


def test_lifespan_releases_started_agent_service_when_later_startup_step_fails(tmp_path, monkeypatch):
    import asyncio

    import backend.main as module

    monkeypatch.setitem(module.config["storage"], "notes_dir", str(tmp_path / "vault"))
    monkeypatch.setitem(module.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(module.get_plugin_manager(), "dispatch", lambda *_args, **_kwargs: None)
    released = []

    class StartedAgentService:
        async def shutdown(self):
            released.append("agent")

    service = StartedAgentService()

    async def start_agents(*_args, **_kwargs):
        module._default_runtime.agent_service = service
        raise RuntimeError("injected agent recovery failure")

    def warmup(*_args, **_kwargs):
        return asyncio.create_task(asyncio.sleep(0))

    monkeypatch.setattr(module, "_start_story_agents", start_agents)
    monkeypatch.setattr(module, "_warmup_note_index", warmup)

    from fastapi.testclient import TestClient

    with pytest.raises(RuntimeError, match="injected agent recovery failure"):
        with TestClient(module.app):
            pass

    assert released == ["agent"]


def test_root_reports_ui_not_built(main_module, static_root):
    """未构建时 / 必须是明确的 503 + ui_not_built，而不是 500 或假页面。"""
    assert not (static_root / "index.html").exists()

    response = _client(main_module).get("/")

    assert response.status_code == 503, response.text[:500]
    assert response.json()["code"] == "ui_not_built"
    assert "写作界面" in response.json()["message"]
    assert "重新安装" in response.json()["hint"]


def test_non_api_page_route_also_reports_ui_not_built(main_module, static_root):
    """SPA 直达路径同样不得抛出未捕获异常。"""
    response = _client(main_module).get("/some/folder/note")

    assert response.status_code == 503
    assert response.json()["code"] == "ui_not_built"


def test_root_serves_built_index_with_placeholders_replaced(main_module, static_root):
    """前端构建产物存在时，返回真实页面并保留占位替换语义。"""
    static_root.mkdir(parents=True, exist_ok=True)
    (static_root / "index.html").write_text(
        "<html><head><title>__APP_NAME__</title></head><body><h1>__APP_NAME__</h1>"
        "<script src=\"/static/app.js?v=__APP_VERSION__\"></script></body></html>",
        encoding="utf-8",
    )

    response = _client(main_module).get("/")

    assert response.status_code == 200, response.text[:500]
    assert "<title>Yanxu Story</title>" in response.text
    assert "<h1>Yanxu Story</h1>" in response.text
    assert "__APP_NAME__" not in response.text
    assert "__APP_VERSION__" not in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_manifest_uses_the_configured_yanxu_story_name(main_module, static_root):
    static_root.mkdir(parents=True, exist_ok=True)
    (static_root / "manifest.json").write_text(
        '{"name":"__APP_NAME__","short_name":"Yanxu Story"}', encoding="utf-8"
    )

    response = _client(main_module).get("/manifest.json")

    assert response.status_code == 200
    assert response.json() == {"name": "Yanxu Story", "short_name": "Yanxu Story"}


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


def test_theme_and_locale_route_auth_boundaries(main_module, monkeypatch):
    monkeypatch.setitem(main_module.config["authentication"], "enabled", True)
    monkeypatch.setitem(main_module.config["authentication"], "api_key", "test-api-key")
    client = _client(main_module)

    assert client.get("/api/locales").status_code == 200
    assert client.get("/api/themes/light").status_code == 200
    assert client.get("/api/themes").status_code == 401
    assert client.get("/api/themes", headers={"X-API-Key": "test-api-key"}).status_code == 200


def test_repeated_startup_is_safe(main_module, monkeypatch):
    """重复初始化不得叠加副作用或报错。"""
    from fastapi.testclient import TestClient

    async def _noop_start(*_args, **_kwargs):
        return None

    monkeypatch.setattr(main_module, "_start_story_agents", _noop_start)

    for _ in range(2):
        with TestClient(main_module.app):
            pass


def test_lifespan_preserves_note_index_warmup_before_agent_recovery(
    main_module, tmp_path, monkeypatch
):
    """Warmup and queued Agent recovery retain the baseline startup order."""
    import asyncio

    calls = []
    monkeypatch.setitem(main_module.config["storage"], "notes_dir", str(tmp_path / "vault"))
    monkeypatch.setitem(main_module.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    release_index = asyncio.Event()

    class PluginHost:
        def start_all(self):
            pass

        def stop_all(self):
            pass

        def dispatch(self, hook_name):
            calls.append(hook_name)

    class AgentHost:
        async def shutdown(self):
            calls.append("agent-shutdown")
            release_index.set()

    async def finish_index_warmup():
        await release_index.wait()
        calls.append("note-index-stopped")

    monkeypatch.setattr(main_module, "get_plugin_manager", lambda: PluginHost())
    monkeypatch.setattr(main_module, "_sweep_stale_archives", lambda: calls.append("archive-sweep"))
    monkeypatch.setattr(main_module, "_recover_story_jobs", lambda: calls.append("story-recovery"))
    monkeypatch.setattr(main_module._default_runtime, "agent_service", AgentHost())

    def warmup(_notes_dir):
        calls.append("note-index-warmup")
        return asyncio.create_task(finish_index_warmup())

    async def start_agents():
        calls.append("agent-recovery")

    monkeypatch.setattr(main_module, "_warmup_note_index", warmup)
    monkeypatch.setattr(main_module, "_start_story_agents", start_agents)

    from fastapi.testclient import TestClient

    with TestClient(main_module.app):
        pass

    assert calls == [
        "on_app_startup",
        "archive-sweep",
        "story-recovery",
        "note-index-warmup",
        "agent-recovery",
        "agent-shutdown",
        "note-index-stopped",
        "on_app_shutdown",
    ]


def test_startup_recovers_story_engine_documents_before_serving(main_module, tmp_path, monkeypatch):
    from backend.document_service import DocumentService
    from backend.story_engine_recovery import StoryEngineDocumentCoordinator

    monkeypatch.setitem(main_module.config["storage"], "notes_dir", str(tmp_path / "vault"))
    context = main_module.context_for_runtime(main_module._default_runtime)
    store = context.story_store
    store.get_project()
    notes_root = context.notes_root
    notes_root.mkdir(parents=True, exist_ok=True)
    (notes_root / "entities.md").write_text("before\n", encoding="utf-8")
    (notes_root / "extensions.md").write_text("before\n", encoding="utf-8")
    files = [
        {"path": "entities.md", "before": "before\n", "after": "after entity\n"},
        {"path": "extensions.md", "before": "before\n", "after": "after extension\n"},
    ]
    original_save_path = DocumentService.save_path

    class ProcessBoundary(BaseException):
        pass

    def save_then_crash(service, relative_path, content, **kwargs):
        result = original_save_path(service, relative_path, content, **kwargs)
        if relative_path == "entities.md":
            raise ProcessBoundary()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(DocumentService, "save_path", save_then_crash)
        with pytest.raises(ProcessBoundary):
            StoryEngineDocumentCoordinator(store, notes_root).commit(
                "story-engine:startup-hook",
                args_hash="startup-hook-args",
                files=files,
                database_apply=lambda: {
                    "commit_id": store.create_commit(
                        message="startup recovery", author="author:test"
                    )["id"]
                },
            )

    main_module._recover_story_jobs()

    journal = DocumentService(store, notes_root).documents
    batch = journal.get_story_engine_batch("story-engine:startup-hook")
    assert batch["status"] == "applied"
    assert len(store.list_commits()) == 1
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "after entity\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "after extension\n"


def test_login_page_renders_without_the_built_bundle(main_module, static_root, monkeypatch):
    """认证开启但构建产物缺失时，登录页照样可用（服务端渲染，不读 dist）。"""
    from backend.http.routers import pages

    monkeypatch.setattr(pages, "auth_enabled", lambda: True)

    response = _client(main_module).get("/login")

    assert response.status_code == 200, response.text[:300]
    assert 'name="password"' in response.text


def test_login_page_still_redirects_when_auth_disabled(main_module, static_root, monkeypatch):
    from backend.http.routers import pages

    monkeypatch.setattr(pages, "auth_enabled", lambda: False)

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


def test_material_routes_are_registered_once(tmp_path):
    """AM14：作者资料路由完整、挂在唯一的 app 上，且静态路径没有被参数路由抢走。

    路由表是**装配时**铺开的（import 时还没有），所以用 TestClient 跑一次真实请求面：
    直接读 `/openapi.json`，那里就是服务端真正对外声明的东西。
    """

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend import main

    assert isinstance(main.app, FastAPI)
    assert not [name for name in dir(main) if name in {"app2", "second_app"}]

    main.config["storage"]["notes_dir"] = str(tmp_path)
    main.config["storage"]["plugins_dir"] = str(tmp_path / "plugins")
    with TestClient(main.app) as client:
        spec = client.get("/openapi.json")
        assert spec.status_code == 200, spec.text
        paths = set(spec.json()["paths"])

    for expected in (
        "/api/story/materials/types",
        "/api/story/materials/fields",
        "/api/story/materials/",
        "/api/story/materials/highlights",
        "/api/story/materials/{entity_id}/preferences",
        "/api/story/materials/{entity_id}/values",
        "/api/story/materials/{entity_id}/fields",
    ):
        assert expected in paths, f"缺少作者资料路由：{expected}"

    # 静态路径只声明一次（没有被参数路由重复吞掉）。
    assert sum(1 for path in paths if path == "/api/story/materials/types") == 1


def test_startup_failure_leaves_no_shut_down_agent_service_cached(tmp_path, monkeypatch):
    """HR06：启动失败/正常停止之后，运行时里不能留着**已经关掉**的 agent service。

    最小组合复现（2026-10-18）：
    `tests/test_backend_bootstrap.py::test_lifespan_releases_started_agent_service_when_later_startup_step_fails`
    + `tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped` 会在「创建会话」
    这一步返回 500 —— 上一个用例注入的假 service 在 lifespan 结束后仍被缓存在运行时里，同一个进程里的
    下一次启动就复用了那个已经被 `shutdown()` 的对象。
    """

    import asyncio

    import backend.main as module

    monkeypatch.setitem(module.config["storage"], "notes_dir", str(tmp_path / "vault"))
    monkeypatch.setitem(module.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(module.get_plugin_manager(), "dispatch", lambda *_args, **_kwargs: None)

    class FakeAgentService:
        def __init__(self):
            self.shutdown_calls = 0

        async def shutdown(self):
            self.shutdown_calls += 1

    started: list[FakeAgentService] = []

    async def start_agents(*_args, **_kwargs):
        service = FakeAgentService()
        started.append(service)
        module._default_runtime.agent_service = service
        module._default_runtime.agent_service_root = str(tmp_path / "vault")
        raise RuntimeError("injected agent recovery failure")

    monkeypatch.setattr(module, "_start_story_agents", start_agents)
    monkeypatch.setattr(
        module, "_warmup_note_index", lambda *_args, **_kwargs: asyncio.create_task(asyncio.sleep(0))
    )

    from fastapi.testclient import TestClient

    with pytest.raises(RuntimeError, match="injected agent recovery failure"):
        with TestClient(module.app):
            pass

    assert started[0].shutdown_calls == 1, "失败启动也要把已经起来的 agent service 关掉"
    assert module._default_runtime.agent_service is None, "已 shutdown 的对象还挂在运行时缓存里"
    assert module._default_runtime.agent_service_root == ""
    assert module._default_runtime.local_rag_model_manager is None
