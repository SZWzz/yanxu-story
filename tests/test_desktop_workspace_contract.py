"""桌面版/打包发行物的资源根与工作区位置合同。

两条约束在打包后才真正起作用，所以在这里钉住：

1. 只读资源（``frontend/dist``、``themes``、``locales``、``config.yaml``、``VERSION``）
   必须能跟着冻结后的安装目录走。源码树里的 ``Path(__file__).parent.parent`` 在
   PyInstaller onedir 下会变成 ``_internal``，而安装包另一处放资源也完全可能；显式的
   ``STORYIDE_RESOURCE_ROOT`` 让 sidecar 把「资源在哪」说清楚，而不是靠布局凑巧。
2. ``/api/config`` 要告诉界面当前工作区根目录的**绝对路径**：作者选择的位置不能被
   进程当前目录改写，界面上显示的位置也必须就是后端实际写入的位置。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]


def _snapshot(root: Path, *, notes_dir: str):
    from backend.bootstrap.config import load_config_snapshot

    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n  name: Desktop Story\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {notes_dir}\n  plugins_dir: {root / 'plugins'}\n"
        "authentication:\n  enabled: false\n  password: ''\n  api_key: ''\n  secret_key: ''\n"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("0.6.0a1\n", encoding="utf-8")
    return load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={"STORYIDE_CONFIG_FILE": str(config_path)},
    )


def test_resource_root_prefers_the_explicit_override(tmp_path, monkeypatch):
    from backend.resource_paths import resource_root

    chosen = tmp_path / "installed" / "resources"
    chosen.mkdir(parents=True)
    monkeypatch.setenv("STORYIDE_RESOURCE_ROOT", str(chosen))

    assert resource_root() == chosen.resolve()


def test_resource_root_uses_the_frozen_bundle_directory(tmp_path, monkeypatch):
    from backend.resource_paths import resource_root

    monkeypatch.delenv("STORYIDE_RESOURCE_ROOT", raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)

    assert resource_root() == (tmp_path / "bundle")


def test_resource_root_defaults_to_the_source_tree(monkeypatch):
    from backend.resource_paths import resource_root

    monkeypatch.delenv("STORYIDE_RESOURCE_ROOT", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)

    assert resource_root() == REPO_ROOT


def test_blank_resource_root_override_is_treated_as_unset(monkeypatch):
    """空字符串必须等价于「没设」，否则一个空环境变量会把资源根指到 cwd。"""

    from backend.resource_paths import resource_root

    monkeypatch.setenv("STORYIDE_RESOURCE_ROOT", "   ")
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)

    assert resource_root() == REPO_ROOT


def test_app_module_derives_read_only_asset_dirs_from_the_resource_root(tmp_path):
    """子进程里设好覆盖，导入后三条路径必须一起跟着走。"""

    resources = tmp_path / "app-resources"
    resources.mkdir()
    script = (
        "import json\n"
        "from backend import main\n"
        "print(json.dumps({\n"
        "    'root': str(main.RESOURCE_ROOT),\n"
        "    'themes': str(main.THEMES_DIR),\n"
        "    'locales': str(main.LOCALES_DIR),\n"
        "    'static': str(main.static_path),\n"
        "}))\n"
    )
    result = run_python_child(
        ["-c", script],
        extra_env={"STORYIDE_RESOURCE_ROOT": str(resources)},
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {
        "root": str(resources),
        "themes": str(resources / "themes"),
        "locales": str(resources / "locales"),
        "static": str(resources / "frontend" / "dist"),
    }


def test_config_snapshot_finds_startup_files_under_the_resource_root(tmp_path, monkeypatch):
    """``config.yaml``/``VERSION`` 也要能从资源根读到，而不是只在源码树里找。"""

    from backend.resource_paths import resource_root

    resources = tmp_path / "resources"
    resources.mkdir()
    (resources / "config.yaml").write_text(
        "app:\n  name: Packaged Story\n"
        "server:\n  host: 127.0.0.1\n  port: 8123\n"
        "storage:\n  notes_dir: ./data\n  plugins_dir: ./plugins\n"
        "authentication:\n  enabled: false\n",
        encoding="utf-8",
    )
    (resources / "VERSION").write_text("0.6.0a1\n", encoding="utf-8")
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()

    from backend.bootstrap import config as boot_config

    monkeypatch.setattr(boot_config, "resource_root", resource_root, raising=True)
    monkeypatch.setenv("STORYIDE_RESOURCE_ROOT", str(resources))
    monkeypatch.chdir(elsewhere)

    snapshot = boot_config.load_config_snapshot(environ={"STORYIDE_RESOURCE_ROOT": str(resources)})

    assert snapshot.config_path == resources / "config.yaml"
    assert snapshot.as_dict()["app"]["version"] == "0.6.0a1"


def test_api_config_reports_the_absolute_workspace_root(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    vault = tmp_path / "vault"
    snapshot = _snapshot(tmp_path / "state", notes_dir=str(vault))
    app = main.create_app(snapshot)

    with TestClient(app) as client:
        response = client.get("/api/config")

    assert response.status_code == 200
    workspace = response.json()["workspaceRoot"]
    # 后端自己解析出来的那个位置就是界面上显示的位置，且一定是绝对路径：
    # 作者选中的目录不会因为进程当前目录变化而被读成另一个地方。
    assert workspace == str(app.state.runtime.vault_root)
    assert workspace == str(vault.resolve())
    assert Path(workspace).is_absolute()


def test_project_catalog_reports_the_same_absolute_workspace_root(tmp_path):
    """新建项目面板直接读目录响应，不该再拼一个可能不同的路径。"""

    from fastapi.testclient import TestClient

    from backend import main

    vault = tmp_path / "vault"
    app = main.create_app(_snapshot(tmp_path / "state", notes_dir=str(vault)))

    with TestClient(app) as client:
        response = client.get("/api/story/projects")

    assert response.status_code == 200
    assert response.json()["workspace_root"] == str(vault.resolve())
