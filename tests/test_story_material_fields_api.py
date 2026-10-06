"""AM14：扩展字段与值的 HTTP 面（真实 TestClient + 临时 vault）。"""

from __future__ import annotations

import json
import pathlib

from backend.story_material_field_rules import MATERIAL_WRITE_MAX_BYTES
from material_fixtures import (  # noqa: F401
    create_material_project,
    material_api_client,
    open_material_store,
)

FIELDS_URL = "/api/story/materials/fields"
LIBRARY_URL = "/api/story/materials/"
PROJECT = "alpha"


def _entity(store, kind: str, name: str):
    return store.create_entity(kind=kind, name=name)


def test_field_definition_crud_over_http(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    _entity(store, "place", "雾港")

    created = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:place", "label": "交通", "value_type": "text"},
    )
    assert created.status_code == 200, created.text
    field = created.json()
    assert field["value_type"] == "text"
    assert field["is_private"] is False

    listed = material_api_client.get(
        FIELDS_URL, params={"project_id": PROJECT, "type_key": "builtin:place"}
    )
    assert [row["id"] for row in listed.json()["fields"]] == [field["id"]]

    renamed = material_api_client.patch(
        f"{FIELDS_URL}/{field['id']}?project_id={PROJECT}",
        json={"label": "通行", "expected_revision_id": field["revision_id"]},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["id"] == field["id"]

    stale = material_api_client.patch(
        f"{FIELDS_URL}/{field['id']}?project_id={PROJECT}",
        json={"label": "交通", "expected_revision_id": field["revision_id"]},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"

    bad_config = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:place", "label": "重量", "value_type": "number", "config": {"default": 1}},
    )
    assert bad_config.status_code == 400
    unknown_type = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:not-a-kind", "label": "层级", "value_type": "text"},
    )
    assert unknown_type.status_code == 404


def test_values_round_trip_over_http_with_document_sync(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    entity = _entity(store, "object", "充能器")
    field = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:object", "label": "充能", "value_type": "number"},
    ).json()

    saved = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {field["id"]: "0"}, "expected_revision_id": entity["revision_id"]},
    )

    assert saved.status_code == 200, saved.text
    payload = saved.json()
    assert payload["values"] == {field["id"]: "0"}
    assert payload["revision_id"] != entity["revision_id"]
    # 有 notes_root 时值也进 `自定义资料.md`，回执把 document_sync 带出来。
    assert payload["document_sync"]["changed"] is True
    notes_file = tmp_path / "vault" / ".storyide" / "projects" / PROJECT / "notes" / "自定义资料.md"
    assert notes_file.is_file()
    assert "0" in notes_file.read_text(encoding="utf-8")

    read = material_api_client.get(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}"
    )
    assert read.json()["values"] == {field["id"]: "0"}

    cleared = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {field["id"]: None}, "expected_revision_id": payload["revision_id"]},
    )
    assert cleared.json()["values"] == {}
    assert [row["id"] for row in cleared.json()["definitions"]] == [field["id"]]


def test_the_http_body_budget_is_enforced_before_any_write(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    entity = _entity(store, "place", "雾港")
    field = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:place", "label": "详述", "value_type": "long_text"},
    ).json()
    oversized = "雾" * (MATERIAL_WRITE_MAX_BYTES // 3 + 2000)

    response = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {field["id"]: oversized}, "expected_revision_id": entity["revision_id"]},
    )

    assert response.status_code == 413, response.text[:200]
    assert material_api_client.get(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}"
    ).json()["values"] == {}


def test_attaching_fields_is_bounded_and_type_checked_over_http(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    entity = _entity(store, "object", "铜钥匙")
    place = _entity(store, "place", "雾港")
    fields = [
        material_api_client.post(
            FIELDS_URL, params={"project_id": PROJECT},
            json={"type_key": "builtin:object", "label": f"字段{index}", "value_type": "text"},
        ).json()
        for index in range(33)
    ]

    over = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/fields?project_id={PROJECT}",
        json={"field_ids": [row["id"] for row in fields], "expected_revision_id": entity["revision_id"]},
    )
    assert over.status_code == 400
    assert material_api_client.get(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}"
    ).json()["definitions"] == []

    attached = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/fields?project_id={PROJECT}",
        json={"field_ids": [row["id"] for row in fields[:32]], "expected_revision_id": entity["revision_id"]},
    )
    assert attached.status_code == 200, attached.text
    assert len(attached.json()["definitions"]) == 32

    wrong_type = material_api_client.post(
        f"{LIBRARY_URL}{place['id']}/fields?project_id={PROJECT}",
        json={"field_ids": [fields[0]["id"]], "expected_revision_id": place["revision_id"]},
    )
    assert wrong_type.status_code == 400


def test_values_and_fields_are_project_scoped_over_http(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    create_material_project(material_api_client, project_id="beta")
    alpha_store = open_material_store(tmp_path, project_id=PROJECT)
    entity = _entity(alpha_store, "object", "铜钥匙")
    field = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:object", "label": "充能", "value_type": "number"},
    ).json()
    material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {field["id"]: "1"}, "expected_revision_id": entity["revision_id"]},
    )

    beta_fields = material_api_client.get(
        FIELDS_URL, params={"project_id": "beta", "type_key": "builtin:object"}
    )
    assert beta_fields.status_code == 200
    assert beta_fields.json()["fields"] == []

    # 跨项目的 field_id 落不进 beta：记的是「这条资料不属于本项目」。
    foreign = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id=beta",
        json={"values": {field["id"]: "1"}, "expected_revision_id": ""},
    )
    assert foreign.status_code in {400, 404}


def test_a_private_field_only_binds_its_own_entry_over_http(tmp_path, material_api_client):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    mine = _entity(store, "object", "铜钥匙")
    other = _entity(store, "object", "铁钥匙")

    private = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={
            "type_key": "builtin:object", "label": "锈迹", "value_type": "text",
            "owner_entity_id": mine["id"],
        },
    )
    assert private.status_code == 200, private.text
    assert private.json()["is_private"] is True

    attached = material_api_client.post(
        f"{LIBRARY_URL}{other['id']}/fields?project_id={PROJECT}",
        json={"field_ids": [private.json()["id"]], "expected_revision_id": other["revision_id"]},
    )
    assert attached.status_code == 400
    assert json.dumps(attached.json(), ensure_ascii=False)


def test_choice_field_options_and_values_over_http(material_api_client, tmp_path):  # noqa: F811
    """AM17 前半：选项端点 + choice 值（CAS、重名、停用拒新值、旧值仍可读）。"""

    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    entity = _entity(store, "character", "顾宁")
    field = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:character", "label": "阵营", "value_type": "choice"},
    ).json()

    options_url = f"{FIELDS_URL}/{field['id']}/options?project_id={PROJECT}"
    created = material_api_client.post(
        options_url, json={"label": "苍梧", "expected_revision_id": field["revision_id"]}
    )
    assert created.status_code == 200, created.text
    option = created.json()["option"]
    revision = created.json()["field_revision_id"]
    assert option["active"] is True

    stale = material_api_client.post(
        options_url, json={"label": "南屿", "expected_revision_id": field["revision_id"]}
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"

    duplicate = material_api_client.post(
        options_url, json={"label": " 苍梧 ", "expected_revision_id": revision}
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "option_name_taken"

    saved = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {field["id"]: option["id"]}, "expected_revision_id": entity["revision_id"]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["values"][field["id"]] == option["id"]
    assert saved.json()["options"][field["id"]][0]["label"] == "苍梧"

    stopped = material_api_client.patch(
        f"{FIELDS_URL}/{field['id']}/options/{option['id']}?project_id={PROJECT}",
        json={"active": False, "expected_revision_id": revision},
    )
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["option"]["active"] is False

    after = material_api_client.get(f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}").json()
    assert after["values"][field["id"]] == option["id"]

    refused = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={
            "values": {field["id"]: option["id"]},
            "expected_revision_id": saved.json()["revision_id"],
        },
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "option_inactive"

    unknown = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {field["id"]: "mopt_missing"}, "expected_revision_id": saved.json()["revision_id"]},
    )
    assert unknown.status_code == 400


def test_field_promotion_preview_and_promote_over_http(material_api_client, tmp_path):  # noqa: F811
    """私有字段提升为共享：作者接口给影响预览，确认时带字段 revision 与预览指纹。"""

    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    owner = _entity(store, "place", "雾港")
    _entity(store, "place", "旧灯塔")
    _entity(store, "character", "顾宁")

    field = material_api_client.post(
        FIELDS_URL,
        params={"project_id": PROJECT},
        json={
            "type_key": "builtin:place",
            "label": "交通",
            "value_type": "text",
            "owner_entity_id": owner["id"],
        },
    ).json()
    assert field["is_private"] is True

    preview = material_api_client.get(
        f"{FIELDS_URL}/{field['id']}/promotion-preview", params={"project_id": PROJECT}
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["status"] == "private"
    assert body["affected_entry_count"] == 1
    assert body["sample_entry_names"] == ["旧灯塔"]
    assert body["copies_values"] is False and body["keeps_values"] is True
    assert body["preview_hash"]

    # 指纹对不上：拒绝，字段还是私有的。
    stale = material_api_client.post(
        f"{FIELDS_URL}/{field['id']}/promote",
        params={"project_id": PROJECT},
        json={"expected_revision_id": body["field_revision_id"], "preview_hash": "deadbeef"},
    )
    assert stale.status_code == 409, stale.text

    promoted = material_api_client.post(
        f"{FIELDS_URL}/{field['id']}/promote",
        params={"project_id": PROJECT},
        json={
            "expected_revision_id": body["field_revision_id"],
            "preview_hash": body["preview_hash"],
        },
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["is_private"] is False
    assert promoted.json()["id"] == field["id"]


def test_field_promotion_preview_returns_404_for_an_unknown_field(material_api_client):  # noqa: F811
    create_material_project(material_api_client)

    response = material_api_client.get(
        f"{FIELDS_URL}/mfield_missing/promotion-preview", params={"project_id": PROJECT}
    )

    assert response.status_code == 404
