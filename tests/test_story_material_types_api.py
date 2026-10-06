"""AM14：类型目录的 HTTP 面（真实 TestClient + 临时 vault）。"""

from __future__ import annotations

from material_fixtures import (  # noqa: F401
    create_material_project,
    material_api_client,
    material_notes,
    open_material_store,
)

TYPES_URL = "/api/story/materials/types"
LIBRARY_URL = "/api/story/materials/"


def _seed(tmp_path, project_id: str = "alpha"):
    return open_material_store(tmp_path, project_id=project_id)


def test_types_are_listed_with_the_preset_projection(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)

    listed = material_api_client.get(TYPES_URL, params={"project_id": "alpha"})

    assert listed.status_code == 200, listed.text
    rows = {row["id"]: row for row in listed.json()["types"]}
    assert rows["builtin:place"]["label"] == "地点"
    assert rows["builtin:place"]["is_builtin"] is True
    assert not any(row["id"].startswith("mtype_") for row in rows.values())


def test_type_crud_over_http(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)

    created = material_api_client.post(
        TYPES_URL, params={"project_id": "alpha"}, json={"label": "种族"}
    )
    assert created.status_code == 200, created.text
    race = created.json()
    assert race["id"].startswith("mtype_")
    assert race["base_kind"] == "generic"
    assert race["active"] is True

    renamed = material_api_client.patch(
        f"{TYPES_URL}/{race['id']}?project_id=alpha",
        json={"label": "族群", "expected_revision_id": race["revision_id"]},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["id"] == race["id"]

    # 陈旧 revision 与改 base_kind 都被拒，且各自带得走 code。
    stale = material_api_client.patch(
        f"{TYPES_URL}/{race['id']}?project_id=alpha",
        json={"label": "种族", "expected_revision_id": race["revision_id"]},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"

    immutable = material_api_client.patch(
        f"{TYPES_URL}/{race['id']}?project_id=alpha",
        json={"base_kind": "place", "expected_revision_id": renamed.json()["revision_id"]},
    )
    assert immutable.status_code == 400

    reserved = material_api_client.post(
        TYPES_URL, params={"project_id": "alpha"}, json={"label": "人物"}
    )
    assert reserved.status_code == 400
    duplicate = material_api_client.post(
        TYPES_URL, params={"project_id": "alpha"}, json={"label": " 族群 "}
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "type_name_taken"

    stopped = material_api_client.patch(
        f"{TYPES_URL}/{race['id']}?project_id=alpha",
        json={"active": False, "expected_revision_id": renamed.json()["revision_id"]},
    )
    assert stopped.status_code == 200
    assert stopped.json()["active"] is False
    assert race["id"] not in {
        row["id"] for row in material_api_client.get(
            TYPES_URL, params={"project_id": "alpha"}
        ).json()["types"]
    }
    assert race["id"] in {
        row["id"] for row in material_api_client.get(
            TYPES_URL, params={"project_id": "alpha", "include_inactive": "true"}
        ).json()["types"]
    }


def test_a_custom_type_creates_an_author_only_entry_over_http(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    race = material_api_client.post(
        TYPES_URL, params={"project_id": "alpha"}, json={"label": "种族"}
    ).json()

    created = material_api_client.post(
        LIBRARY_URL, params={"project_id": "alpha"},
        json={"type_id": race["id"], "name": "龙族", "summary": "山脊上的族"},
    )

    assert created.status_code == 200, created.text
    entry = created.json()
    assert entry["type_id"] == race["id"]
    assert entry["kind"] == "generic"
    assert entry["model_policy"] == "author_only"

    store = _seed(tmp_path)
    verdict = store.record_scope(record_type="entity", record_id=entry["id"])
    assert verdict["allowed"] is False
    assert "山脊上的族" not in str(verdict)

    # 有了条目就不能删类型（type_in_use），空类型可以。
    blocked = material_api_client.delete(
        f"{TYPES_URL}/{race['id']}", params={"project_id": "alpha", "expected_revision_id": race["revision_id"]}
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "type_in_use"

    empty = material_api_client.post(
        TYPES_URL, params={"project_id": "alpha"}, json={"label": "空类型"}
    ).json()
    removed = material_api_client.delete(
        f"{TYPES_URL}/{empty['id']}",
        params={"project_id": "alpha", "expected_revision_id": empty["revision_id"]},
    )
    assert removed.status_code == 200, removed.text


def test_types_are_project_scoped_over_http(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    create_material_project(material_api_client, project_id="beta")
    alpha = material_api_client.post(
        TYPES_URL, params={"project_id": "alpha"}, json={"label": "种族"}
    ).json()

    beta_types = material_api_client.get(TYPES_URL, params={"project_id": "beta"}).json()["types"]
    assert alpha["id"] not in {row["id"] for row in beta_types}

    foreign = material_api_client.patch(
        f"{TYPES_URL}/{alpha['id']}?project_id=beta",
        json={"label": "越界", "expected_revision_id": alpha["revision_id"]},
    )
    assert foreign.status_code == 404


def test_a_preset_type_still_creates_a_plain_entity(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)

    created = material_api_client.post(
        LIBRARY_URL, params={"project_id": "alpha"},
        json={"type_id": "builtin:organization", "name": "青云宗"},
    )

    assert created.status_code == 200, created.text
    assert created.json()["kind"] == "organization"
    # `generic` 不是可创建的预设类型：它只承载自定义类型。
    rejected = material_api_client.post(
        LIBRARY_URL, params={"project_id": "alpha"},
        json={"type_id": "builtin:generic", "name": "不该有"},
    )
    assert rejected.status_code == 404
