"""AM20：复制的 HTTP 面（真实 TestClient + 临时 vault）。"""

from __future__ import annotations

from material_fixtures import (  # noqa: F401
    create_material_project,
    material_api_client,
    open_material_store,
)

PROJECT = "alpha"
LIBRARY_URL = "/api/story/materials/"


def test_copy_preview_execute_and_replay_over_http(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="灯塔守望者")

    preview = material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy-preview?project_id={PROJECT}",
        json={"new_name": "顾宁副本", "selected_paths": ["summary"], "source_revision": hero["revision_id"]},
    )
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["copy_payload"]["summary"] == "灯塔守望者"
    assert payload["selected_paths"] == ["summary"]

    body = {
        "new_name": "顾宁副本",
        "selected_paths": ["summary"],
        "source_revision": hero["revision_id"],
        "preview_hash": payload["preview_hash"],
        "operation_id": "op-http-1",
    }
    first = material_api_client.post(f"{LIBRARY_URL}{hero['id']}/copy?project_id={PROJECT}", json=body)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "completed"
    new_id = first.json()["entity_id"]
    assert new_id != hero["id"]

    # 同一个 operation_id 再来一次：回原结果，不双建。
    second = material_api_client.post(f"{LIBRARY_URL}{hero['id']}/copy?project_id={PROJECT}", json=body)
    assert second.status_code == 200, second.text
    assert second.json()["replayed"] is True
    assert second.json()["entity_id"] == new_id
    copies = [row for row in store.list_entities(status=None) if row["name"] == "顾宁副本"]
    assert len(copies) == 1

    receipt = material_api_client.get(
        f"{LIBRARY_URL}operations/op-http-1?project_id={PROJECT}"
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["status"] == "completed"
    assert receipt.json()["result"]["entity_id"] == new_id


def test_the_http_copy_refuses_bad_input_with_clear_codes(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")

    unsupported = material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy-preview?project_id={PROJECT}",
        json={"new_name": "副本", "selected_paths": ["relationships"], "source_revision": hero["revision_id"]},
    )
    assert unsupported.status_code == 400
    assert "unsupported copy path" in unsupported.text

    stale = material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy?project_id={PROJECT}",
        json={
            "new_name": "副本", "selected_paths": ["summary"], "source_revision": hero["revision_id"],
            "preview_hash": "sha256:wrong", "operation_id": "op-http-bad",
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "preview_stale"

    missing = material_api_client.get(f"{LIBRARY_URL}operations/op-unknown?project_id={PROJECT}")
    assert missing.status_code == 404


def test_copy_receipts_are_project_scoped(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    create_material_project(material_api_client, project_id="beta")
    store = open_material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")
    preview = material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy-preview?project_id={PROJECT}",
        json={"new_name": "顾宁副本", "selected_paths": ["summary"], "source_revision": hero["revision_id"]},
    ).json()
    material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy?project_id={PROJECT}",
        json={
            "new_name": "顾宁副本", "selected_paths": ["summary"],
            "source_revision": hero["revision_id"], "preview_hash": preview["preview_hash"],
            "operation_id": "op-http-scoped",
        },
    )

    # 别的项目看不到这条回执（也不该看到它的结果）。
    foreign = material_api_client.get(
        f"{LIBRARY_URL}operations/op-http-scoped?project_id=beta"
    )
    assert foreign.status_code == 404


def test_reconcile_route_reports_the_verdict_for_a_real_copy(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="灯塔守望者")

    preview = material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy-preview?project_id={PROJECT}",
        json={
            "new_name": "顾宁副本",
            "selected_paths": ["summary"],
            "source_revision": hero["revision_id"],
        },
    ).json()
    copied = material_api_client.post(
        f"{LIBRARY_URL}{hero['id']}/copy?project_id={PROJECT}",
        json={
            "new_name": "顾宁副本",
            "selected_paths": ["summary"],
            "source_revision": hero["revision_id"],
            "preview_hash": preview["preview_hash"],
            "operation_id": "op-http-reconcile",
        },
    )
    assert copied.status_code == 200, copied.text
    entity_id = copied.json()["entity_id"]

    response = material_api_client.get(
        f"{LIBRARY_URL}operations/op-http-reconcile/reconcile?project_id={PROJECT}"
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reconcile"] == {
        "operation_id": "op-http-reconcile",
        "verdict": "consistent",
        "status": "completed",
        "entity_id": entity_id,
    }
    assert body["receipt"]["status"] == "completed"


def test_reconcile_route_is_honest_about_missing_receipts(material_api_client):  # noqa: F811
    create_material_project(material_api_client)

    response = material_api_client.get(
        f"{LIBRARY_URL}operations/op-nope/reconcile?project_id={PROJECT}"
    )

    assert response.status_code == 200, response.text
    assert response.json()["receipt"] is None
    assert response.json()["reconcile"]["verdict"] == "unknown"
