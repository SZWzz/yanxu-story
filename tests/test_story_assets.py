"""V08 形象图：`story_assets` 这个形状接满登记。

`docs/superpowers/plans/2026-10-01-figma-frontend-proposal-plan.md` 的 V08 说的是三件事，
本文件的判据一件件对得上：

* **新增一张项目内的挂靠表**：一个槽（人物立绘 / 地点场景图 / 世界设定示意图 / 组织徽记）
  一条，重复挂同一个槽是换图而不是多一张；
* **上传与挂靠分开**：像素走已有的 `POST /upload-media`，库里只存相对路径 ——
  所以这里量的是路径，不是一个字节数组；
* **上下文只报张数**：`record_scope` 回 `asset_count`，路径不在那一答复里，图片永进 prompt。

新增持久化形状要接满登记（迁移、备份、恢复、快照、差分、删除、项目隔离），
末尾几条判据就是逐格对着这张清单写的。
"""

from __future__ import annotations

import pytest

from backend.story_state import StoryStateError, StoryStateStore


@pytest.fixture
def store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _cast(store: StoryStateStore) -> dict[str, str]:
    return {
        name: store.create_entity(kind="character", name=name)["id"]
        for name in ("示例人物", "陆大有")
    }


def test_an_asset_is_one_row_per_slot_and_re_uploading_replaces_it(store):
    """一个槽一条：再挂一次是换图 —— 比例由角色决定，多挂一张没有第二个位置可放。"""
    ids = _cast(store)
    first = store.add_asset(
        record_type="entity", record_id=ids["示例人物"], role="portrait",
        media_path="attachments/示例人物-立绘.png", label="立绘",
    )
    assert first["id"] and first["role"] == "portrait"
    assert [item["media_path"] for item in store.list_assets(record_type="entity", record_id=ids["示例人物"])] == [
        "attachments/示例人物-立绘.png"
    ]

    replaced = store.add_asset(
        record_type="entity", record_id=ids["示例人物"], role="portrait",
        media_path="attachments/示例人物-立绘-v2.png",
    )
    assert replaced["id"] == first["id"], "同一槽重复挂靠不许变成两条"
    assert [item["media_path"] for item in store.list_assets()] == ["attachments/示例人物-立绘-v2.png"]

    other = store.add_asset(
        record_type="entity", record_id=ids["示例人物"], role="emblem",
        media_path="attachments/示例人物-徽记.png",
    )
    assert {item["role"] for item in store.list_assets(record_type="entity", record_id=ids["示例人物"])} == {
        "portrait", "emblem",
    }
    assert store.remove_asset(other["id"])["id"] == other["id"]
    assert [item["id"] for item in store.list_assets()] == [first["id"]]
    assert store.remove_asset("asset_missing") is None


def test_assets_stay_inside_one_project_and_need_a_real_record(store):
    """项目隔离 + 所指记录必须在：挂到不存在的记录上等于造了一个永远画不出来的槽。"""
    ids = _cast(store)
    beta = StoryStateStore(store.vault_root, project_id="beta")
    beta_entity = beta.create_entity(kind="character", name="别本书的人")["id"]

    with pytest.raises(StoryStateError):
        store.add_asset(record_type="entity", record_id=beta_entity, role="portrait", media_path="a.png")
    with pytest.raises(StoryStateError):
        store.add_asset(record_type="entity", record_id="ent_missing", role="portrait", media_path="a.png")
    with pytest.raises(StoryStateError, match="record type"):
        store.add_asset(record_type="nonsense", record_id=ids["示例人物"], role="portrait", media_path="a.png")

    store.add_asset(record_type="entity", record_id=ids["示例人物"], role="portrait", media_path="alpha.png")
    assert beta.list_assets() == []


def test_the_scope_answer_reports_a_count_and_never_the_path(store):
    """上下文只报「有 1 张形象图」：路径不在范围答复里，所以无从进 prompt。"""
    ids = _cast(store)
    secret_path = "attachments/示例人物-未公开立绘.png"
    store.add_asset(record_type="entity", record_id=ids["示例人物"], role="portrait", media_path=secret_path)

    answer = store.record_scope(record_type="entity", record_id=ids["示例人物"])
    assert answer["asset_count"] == 1
    assert secret_path not in str(answer)
    assert answer["pov_grant_count"] == 0
    assert store.asset_count(record_type="entity", record_id=ids["示例人物"]) == 1


def test_assets_survive_a_commit_restore_and_are_counted_in_a_backup(store):
    """登记 1/2：备份对账 + 快照键 + 恢复。挂靠被恢复抹掉，等于把作者配的图静默收回。"""
    from backend.story_backup import counted_table_names

    ids = _cast(store)
    assert "story_assets" in set(counted_table_names()), "新表没进备份清单"

    asset = store.add_asset(
        record_type="entity", record_id=ids["示例人物"], role="portrait",
        media_path="attachments/示例人物-立绘.png",
    )
    commit = store.create_commit(message="给示例人物配上立绘")
    store.remove_asset(asset["id"])
    assert store.list_assets() == []

    store.restore_commit(commit["id"])
    restored = store.list_assets(record_type="entity", record_id=ids["示例人物"])
    assert [item["media_path"] for item in restored] == ["attachments/示例人物-立绘.png"]


def test_the_history_diff_shows_an_asset_being_attached_and_removed(store):
    """登记 3：差分看得见挂靠的增减，否则历史视图会漏一整类作者改动。"""
    ids = _cast(store)
    base = store.create_commit(message="还没配图")
    asset = store.add_asset(
        record_type="entity", record_id=ids["示例人物"], role="portrait", media_path="attachments/立绘.png",
    )
    attached = store.create_commit(message="挂上立绘")
    store.remove_asset(asset["id"])
    detached = store.create_commit(message="摘掉立绘")

    added = store.diff_commit(base["id"], target_commit_id=attached["id"])
    assert [item["id"] for item in added["assets"]["added"]] == [asset["id"]]
    removed = store.diff_commit(attached["id"], target_commit_id=detached["id"])
    assert [item["id"] for item in removed["assets"]["removed"]] == [asset["id"]]


def test_deleting_a_project_clears_and_counts_its_assets(tmp_path):
    """登记 4/5：项目删除与逐表计数（挂靠先于它所依附的记录删）。"""
    default = StoryStateStore(tmp_path, project_id="default")
    default.get_project()
    default.create_project(project_id="alpha", name="甲项目")
    default.create_project(project_id="beta", name="乙项目")

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    alpha_ids = _cast(alpha)
    alpha.add_asset(record_type="entity", record_id=alpha_ids["示例人物"], role="portrait", media_path="a.png")

    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_ids = _cast(beta)
    beta.add_asset(record_type="entity", record_id=beta_ids["示例人物"], role="portrait", media_path="b.png")

    deleted = alpha.delete_project()["deleted_rows"]
    assert deleted.get("story_assets") == 1, deleted
    assert alpha.list_assets() == []
    assert [item["media_path"] for item in beta.list_assets()] == ["b.png"], "串到别的项目去了"


def test_the_routes_attach_list_and_detach_with_404_on_a_missing_slot(monkeypatch, tmp_path):
    """HTTP 那一层照 `visibility-grants` 的形状：删不存在的挂靠要报 4xx，不能静默 200。"""
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "示例人物"},
    )
    assert created.status_code in (200, 201), created.text
    entity_id = created.json()["id"]

    attached = client.post(
        "/api/story/assets",
        json={
            "record_type": "entity", "record_id": entity_id, "role": "portrait",
            "media_path": "attachments/立绘.png", "label": "立绘",
        },
    )
    assert attached.status_code == 200, attached.text
    asset_id = attached.json()["id"]

    listed = client.get(f"/api/story/assets?record_type=entity&record_id={entity_id}")
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()["assets"]] == [asset_id]

    assert client.delete(f"/api/story/assets/{asset_id}").status_code == 200
    assert client.get(f"/api/story/assets?record_id={entity_id}").json()["assets"] == []
    assert client.delete(f"/api/story/assets/{asset_id}").status_code >= 400
