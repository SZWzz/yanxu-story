"""AM05：资料库投影的 HTTP 面（真实临时 SQLite + TestClient）。

这一层钉的是 transport：项目由 query 解析、envelope 形状、错误码、以及
“别的项目的总数与计数一个都不许漏过来”。
"""

from __future__ import annotations

import pytest

from backend.story_material_preferences import MaterialPreferencesService
from material_fixtures import create_material_project, material_api_client, open_material_store  # noqa: F401

LIBRARY_URL = "/api/story/materials/"
HIGHLIGHTS_URL = "/api/story/materials/highlights"


def _seed(tmp_path, project_id: str = "alpha"):
    store = open_material_store(tmp_path, project_id=project_id)
    preferences = MaterialPreferencesService(store)
    return store, preferences


def _highlight(preferences, store, entity_id: str, order: int) -> None:
    before = preferences.read(entity_id)
    preferences.patch(
        entity_id,
        {"highlight_order": order},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )


def test_the_library_endpoint_returns_the_bounded_envelope(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    store, preferences = _seed(tmp_path)
    character = store.create_entity(kind="character", name="顾宁", summary="守望者")
    place = store.create_entity(kind="place", name="雾港")
    location = store.create_entity(kind="location", name="旧灯塔")
    before = preferences.read(character["id"])
    preferences.patch(character["id"], {"tags": ["主线"]}, before["revision_id"])
    _highlight(preferences, store, location["id"], 0)

    response = material_api_client.get(LIBRARY_URL, params={"project_id": "alpha"})
    assert response.status_code == 200, response.text
    payload = response.json()

    assert set(payload) == {
        "items", "total", "type_counts", "has_more", "limit", "offset", "collection_revision_id",
        # AM16 收尾：整页共用的显示字段标签；仍然是有界投影，只有这一把新键。
        "display_field_labels",
    }
    # 这一页没人勾显示字段：标签就必须是空的，而不是把别的东西塞进来。
    assert payload["display_field_labels"] == {}
    assert payload["total"] == 3
    assert payload["limit"] == 50 and payload["offset"] == 0
    assert payload["has_more"] is False
    assert payload["type_counts"] == {"builtin:character": 1, "builtin:place": 2}
    assert payload["collection_revision_id"] != ""
    by_id = {item["id"]: item for item in payload["items"]}
    assert by_id[character["id"]]["tags"] == ["主线"]
    assert by_id[location["id"]]["type_id"] == "builtin:place"
    assert by_id[location["id"]]["kind"] == "location"
    assert by_id[place["id"]]["summary"] == ""
    # 列表投影不带整份档案/事实/认知。
    assert "profile" not in by_id[place["id"]]

    filtered = material_api_client.get(
        LIBRARY_URL, params={"project_id": "alpha", "type_key": "builtin:place", "q": "灯塔"}
    )
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()["items"]] == [location["id"]]
    assert filtered.json()["type_counts"] == {"builtin:place": 1}


def test_the_highlights_endpoint_is_its_own_bounded_read(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    store, preferences = _seed(tmp_path)
    first = store.create_entity(kind="character", name="顾宁")
    second = store.create_entity(kind="place", name="雾港")
    store.create_entity(kind="object", name="铜钥匙")
    _highlight(preferences, store, second["id"], 0)
    _highlight(preferences, store, first["id"], 1)

    response = material_api_client.get(HIGHLIGHTS_URL, params={"project_id": "alpha"})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert [item["id"] for item in payload["items"]] == [second["id"], first["id"]]
    assert payload["total"] == 2
    assert payload["limit"] == 4

    bounded = material_api_client.get(
        HIGHLIGHTS_URL, params={"project_id": "alpha", "limit": 1}
    )
    assert [item["id"] for item in bounded.json()["items"]] == [second["id"]]
    assert bounded.json()["has_more"] is True


def test_the_library_never_leaks_another_project(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    create_material_project(material_api_client, project_id="beta")
    alpha_store, _alpha_prefs = _seed(tmp_path, "alpha")
    alpha_store.create_entity(kind="character", name="只在 alpha")
    beta_store, _beta_prefs = _seed(tmp_path, "beta")
    beta_store.create_entity(kind="character", name="只在 beta")
    beta_store.create_entity(kind="place", name="也只在 beta")

    alpha = material_api_client.get(LIBRARY_URL, params={"project_id": "alpha"}).json()
    beta = material_api_client.get(LIBRARY_URL, params={"project_id": "beta"}).json()

    assert alpha["total"] == 1
    assert [item["name"] for item in alpha["items"]] == ["只在 alpha"]
    assert beta["total"] == 2
    assert beta["type_counts"] == {"builtin:character": 1, "builtin:place": 1}

    # 未知项目今天由 story_store_for_runtime 抛 StoryStateError → story_http_error 映射成 400，
    # 与既有 17 个 story 路由同形。计划 §3.3 的 404 not_found 归 AM14 的错误码统一（那里才有 MaterialError）。
    missing = material_api_client.get(LIBRARY_URL, params={"project_id": "nowhere"})
    assert missing.status_code == 400
    assert "nowhere" in missing.text


def test_bad_window_and_scope_are_400(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)

    for params in (
        {"project_id": "alpha", "limit": 0},
        {"project_id": "alpha", "limit": 999},
        {"project_id": "alpha", "offset": -1},
        {"project_id": "alpha", "status": "recent"},
        {"project_id": "alpha", "sort": "random"},
    ):
        response = material_api_client.get(LIBRARY_URL, params=params)
        assert response.status_code == 400, (params, response.text)


def test_the_preferences_endpoint_owns_its_own_revision_and_collection(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    store, _preferences = _seed(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")
    url = f"{LIBRARY_URL}{hero['id']}/preferences"

    fresh = material_api_client.get(url, params={"project_id": "alpha"})
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["tags"] == [] and fresh.json()["highlight_order"] is None

    tagged = material_api_client.patch(
        url, params={"project_id": "alpha"},
        json={"tags": ["  主线  ", "主线", "MAIN"], "display_fields": ["goals"], "expected_revision_id": ""},
    )
    assert tagged.status_code == 200, tagged.text
    assert tagged.json()["tags"] == ["主线", "MAIN"]
    assert tagged.json()["display_fields"] == ["goals"]
    # 偏好不动实体正典 revision。
    assert store.get_entity(hero["id"])["revision_id"] == hero["revision_id"]

    highlighted = material_api_client.patch(
        url, params={"project_id": "alpha"},
        json={
            "highlight_order": 0,
            "expected_revision_id": tagged.json()["revision_id"],
            "expected_collection_revision": tagged.json()["collection_revision_id"],
        },
    )
    assert highlighted.status_code == 200, highlighted.text
    assert highlighted.json()["highlight_order"] == 0
    assert highlighted.json()["collection_revision_id"] != tagged.json()["collection_revision_id"]

    stale = material_api_client.patch(
        url, params={"project_id": "alpha"},
        json={"tags": ["支线"], "expected_revision_id": tagged.json()["revision_id"]},
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "revision_conflict"

    no_collection = material_api_client.patch(
        url, params={"project_id": "alpha"},
        json={"highlight_order": 1, "expected_revision_id": highlighted.json()["revision_id"]},
    )
    assert no_collection.status_code == 400

    unknown_key = material_api_client.patch(
        url, params={"project_id": "alpha"},
        json={"colour": "red", "expected_revision_id": highlighted.json()["revision_id"]},
    )
    assert unknown_key.status_code == 400


def test_the_preferences_endpoint_refuses_another_projects_entity(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    create_material_project(material_api_client, project_id="beta")
    beta_store, _ = _seed(tmp_path, "beta")
    foreign = beta_store.create_entity(kind="character", name="只在 beta")

    response = material_api_client.patch(
        f"{LIBRARY_URL}{foreign['id']}/preferences", params={"project_id": "alpha"},
        json={"tags": ["越界"], "expected_revision_id": ""},
    )

    assert response.status_code == 400
    assert "not found" in response.text
