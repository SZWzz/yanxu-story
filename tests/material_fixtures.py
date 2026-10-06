"""面向作者资料库专项（AM00–AM23）的共用夹具。

只打开 pytest 的 ``tmp_path``：``material_store`` 建一个临时 vault 与项目，
``material_notes`` 给一个显式临时文档根，``material_api_client`` 完整替换
runtime/config/context，不把任何真实 ``data/.storyide`` 路径留在进程里。

本文件不是测试模块（文件名不匹配 ``test_*.py``），因此不会被 pytest 收集；
夹具自身的证据在 ``tests/test_material_fixtures.py``。计划见
docs/superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md。

用法：``from material_fixtures import material_api_client`` 把 pytest 夹具显式导进
测试模块（pytest 不从非 ``test_*`` 模块自动注册夹具），直接调用
``material_store`` / ``material_notes`` 即可。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.story_state import StoryStateStore

DEFAULT_MATERIAL_PROJECT_ID = "alpha"


def open_material_store(
    tmp_path, project_id: str = DEFAULT_MATERIAL_PROJECT_ID
) -> StoryStateStore:
    """只打开 ``tmp_path`` 里的临时 vault，不建项目。

    给“项目已经由 HTTP 建好、现在要直接断言同一份 SQLite”的用例用；
    ``material_store`` 会在其上再调一次 ``create_project``。
    """

    return StoryStateStore(Path(tmp_path) / "vault", project_id=project_id)


def material_store(tmp_path, project_id: str = DEFAULT_MATERIAL_PROJECT_ID) -> StoryStateStore:
    """一个只活在 ``tmp_path`` 里的临时 vault，并已建好 ``project_id``。

    vault 根固定为 ``tmp_path/"vault"``，与 ``material_api_client`` 的
    ``notes_dir`` 指向同一个 ``story.sqlite3``，这样直接 store 断言与 HTTP
    断言看到的是同一份项目数据。
    """

    store = open_material_store(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id)
    return store


def material_notes(tmp_path, name: str = "notes") -> Path:
    """显式临时文档根；与 vault 分开，调用方自己决定往里面写什么。"""

    root = Path(tmp_path) / name
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture()
def material_api_client(monkeypatch, tmp_path):
    """完整替换 vault/plugins/config/context 的 TestClient。

    只猴补一个 store 会把真实 ``data/.storyide`` 路径留在 ``main.config`` 与
    项目 context 注册表里；这里沿用 ``tests/test_story_blueprint_api.py`` 的
    既有做法，替换 ``main.config["storage"]`` 并重建注册表，再走 app lifespan。
    """

    from fastapi.testclient import TestClient

    from backend import main
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(Path(tmp_path) / "vault"))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(Path(tmp_path) / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def create_material_project(client, project_id: str = DEFAULT_MATERIAL_PROJECT_ID) -> Any:
    """在 ``material_api_client`` 上建项目；后续资料库请求都带这个 project_id。"""

    response = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": project_id},
    )
    assert response.status_code == 200, response.text
    return response
