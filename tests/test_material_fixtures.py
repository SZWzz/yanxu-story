"""AM00 环境自证：材料专项夹具只在 ``tmp_path`` 里建数据。

这不是产品行为的 RED/GREEN 用例 —— AM00 不改运行时代码。它锁定的是夹具本身：
临时 vault、显式 notes 根、以及 HTTP client 与直接 store 指向同一份临时
``story.sqlite3``，并且真实 ``data/.storyide`` 不在任何解析路径上。
"""

from __future__ import annotations

from pathlib import Path

from material_fixtures import (
    DEFAULT_MATERIAL_PROJECT_ID,
    create_material_project,
    material_api_client,
    material_notes,
    material_store,
    open_material_store,
)


def test_material_store_keeps_everything_under_tmp_path(tmp_path):
    store = material_store(tmp_path)

    vault = Path(tmp_path) / "vault"
    assert vault.is_dir()
    assert (vault / ".storyide" / "story.sqlite3").is_file()

    project = store.get_project(create_if_missing=False)
    assert project["id"] == DEFAULT_MATERIAL_PROJECT_ID


def test_material_store_honours_project_id(tmp_path):
    store = material_store(tmp_path, project_id="beta")

    assert store.get_project(create_if_missing=False)["id"] == "beta"


def test_material_notes_is_an_explicit_empty_temp_root(tmp_path):
    notes = material_notes(tmp_path)

    assert notes == Path(tmp_path) / "notes"
    assert notes.is_dir()
    assert list(notes.iterdir()) == []


def test_material_api_client_shares_the_temp_vault_with_material_store(
    material_api_client, tmp_path
):
    create_material_project(material_api_client)

    # 直接打开同一个临时 vault：HTTP 建的项目必须在这里可见。
    store = open_material_store(tmp_path)
    assert store.get_project(create_if_missing=False)["id"] == DEFAULT_MATERIAL_PROJECT_ID

    listed = material_api_client.get("/api/story/projects")
    assert listed.status_code == 200, listed.text
    project_ids = {row["id"] for row in listed.json()["projects"]}
    assert DEFAULT_MATERIAL_PROJECT_ID in project_ids


def test_material_api_client_does_not_reach_the_real_vault(material_api_client):
    from backend import main

    resolved = Path(main.config["storage"]["notes_dir"]).resolve()
    real_vault = (Path(__file__).resolve().parents[1] / "data" / ".storyide").resolve()

    assert real_vault != resolved
    assert real_vault not in resolved.parents
