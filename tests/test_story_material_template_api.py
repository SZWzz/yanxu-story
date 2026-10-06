"""AM18：模板的 HTTP 面（真实 TestClient + 临时 vault）。"""

from __future__ import annotations

from material_fixtures import (  # noqa: F401
    create_material_project,
    material_api_client,
    open_material_store,
)

PROJECT = "alpha"
LIBRARY_URL = "/api/story/materials/"
FIELDS_URL = "/api/story/materials/fields"
TEMPLATES_URL = "/api/story/materials/templates"


def _field(material_api_client, label: str, value_type: str = "text") -> dict:  # noqa: F811
    created = material_api_client.post(
        FIELDS_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:place", "label": label, "value_type": value_type},
    )
    assert created.status_code == 200, created.text
    return created.json()


def test_template_crud_preview_and_apply_over_http(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    first = _field(material_api_client, "交通")
    second = _field(material_api_client, "层级", "number")

    created = material_api_client.post(
        TEMPLATES_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:place", "label": "港口起点", "field_ids": [first["id"], second["id"]]},
    )
    assert created.status_code == 200, created.text
    template = created.json()
    assert template["field_ids"] == [first["id"], second["id"]]

    listed = material_api_client.get(
        TEMPLATES_URL, params={"project_id": PROJECT, "type_key": "builtin:place"}
    )
    assert [row["id"] for row in listed.json()["templates"]] == [template["id"]]

    preview = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-preview?project_id={PROJECT}",
        json={
            "template_id": template["id"],
            "entity_revision_id": entity["revision_id"],
            "template_revision_id": template["revision_id"],
        },
    )
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["add_fields"] == [first["id"], second["id"]]
    assert payload["values_written"] == 0

    body = {
        "template_id": template["id"],
        "entity_revision_id": entity["revision_id"],
        "template_revision_id": template["revision_id"],
        "preview_hash": payload["preview_hash"],
    }
    applied = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-apply?project_id={PROJECT}", json=body
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["added_field_ids"] == [first["id"], second["id"]]
    assert applied.json()["values_written"] == 0

    values = material_api_client.get(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}"
    ).json()
    # 模板只补绑定，不生成空值。
    assert values["values"] == {}
    assert sorted(row["id"] for row in values["definitions"]) == sorted([first["id"], second["id"]])

    # 再应用一次：没有新增，也不会覆盖任何已填值。
    saved = material_api_client.patch(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}",
        json={"values": {first["id"]: "渡船"}, "expected_revision_id": applied.json()["revision_id"]},
    )
    again_preview = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-preview?project_id={PROJECT}",
        json={
            "template_id": template["id"],
            "entity_revision_id": saved.json()["revision_id"],
            "template_revision_id": template["revision_id"],
        },
    ).json()
    assert again_preview["add_fields"] == []
    assert again_preview["existing_fields"] == [first["id"], second["id"]]
    again = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-apply?project_id={PROJECT}",
        json={
            "template_id": template["id"],
            "entity_revision_id": saved.json()["revision_id"],
            "template_revision_id": template["revision_id"],
            "preview_hash": again_preview["preview_hash"],
        },
    )
    assert again.status_code == 200, again.text
    assert again.json()["added_field_ids"] == []
    after = material_api_client.get(
        f"{LIBRARY_URL}{entity['id']}/values?project_id={PROJECT}"
    ).json()
    assert after["values"][first["id"]] == "渡船"


def test_template_http_refuses_stale_preview_selections_and_cross_project(
    material_api_client, tmp_path  # noqa: F811
):
    create_material_project(material_api_client)
    create_material_project(material_api_client, project_id="beta")
    store = open_material_store(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = _field(material_api_client, "交通")
    template = material_api_client.post(
        TEMPLATES_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:place", "label": "港口起点", "field_ids": [field["id"]]},
    ).json()

    stale = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-apply?project_id={PROJECT}",
        json={
            "template_id": template["id"],
            "entity_revision_id": entity["revision_id"],
            "template_revision_id": template["revision_id"],
            "preview_hash": "sha256:wrong",
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "preview_stale"

    outside = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-preview?project_id={PROJECT}",
        json={
            "template_id": template["id"],
            "entity_revision_id": entity["revision_id"],
            "template_revision_id": template["revision_id"],
            "selected_field_ids": ["mfield_outside"],
        },
    )
    assert outside.status_code == 400
    assert "not part of this template" in outside.text

    # 别的项目看不到这个模板（模板本身也按项目隔离）。
    beta_field = material_api_client.post(
        FIELDS_URL, params={"project_id": "beta"},
        json={"type_key": "builtin:place", "label": "交通", "value_type": "text"},
    ).json()
    beta_entity = open_material_store(tmp_path, project_id="beta").create_entity(
        kind="place", name="beta 的港"
    )
    foreign = material_api_client.post(
        f"{LIBRARY_URL}{beta_entity['id']}/template-preview?project_id=beta",
        json={
            "template_id": template["id"],
            "entity_revision_id": beta_entity["revision_id"],
            "template_revision_id": template["revision_id"],
        },
    )
    assert foreign.status_code == 404
    assert "unknown material template" in foreign.text
    assert beta_field["id"] != field["id"]

    stopped = material_api_client.patch(
        f"{TEMPLATES_URL}/{template['id']}?project_id={PROJECT}",
        json={"active": False, "expected_revision_id": template["revision_id"]},
    )
    assert stopped.status_code == 200, stopped.text
    inactive = material_api_client.post(
        f"{LIBRARY_URL}{entity['id']}/template-preview?project_id={PROJECT}",
        json={
            "template_id": template["id"],
            "entity_revision_id": entity["revision_id"],
            "template_revision_id": stopped.json()["revision_id"],
        },
    )
    assert inactive.status_code == 409
    assert inactive.json()["detail"]["code"] == "template_inactive"

    bad = material_api_client.post(
        TEMPLATES_URL, params={"project_id": PROJECT},
        json={"type_key": "builtin:character", "label": "类型不适用", "field_ids": [field["id"]]},
    )
    assert bad.status_code == 400
    assert "does not belong to this type" in bad.text
