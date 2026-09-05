"""The first local API slice: project and chapter revision operations."""

from pathlib import Path

import pytest

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_create_and_update_chapter_uses_revision_conflict(tmp_path: Path):
    session = open_project(tmp_path / "book")

    created = api_request(session, "POST", "/api/v1/chapters", {"title": "雨夜", "pov": "林昭", "body": "初稿"})
    assert created.status == 201
    chapter = created.json["chapter"]
    assert chapter["current_revision_id"]

    updated = api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {
        "expected_revision_id": chapter["current_revision_id"],
        "body": "second draft",
    })
    assert updated.status == 200
    assert updated.json["revision"]["body"] == "second draft"

    stale = api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {
        "expected_revision_id": chapter["current_revision_id"],
        "body": "覆盖不了",
    })
    assert stale.status == 409
    assert stale.json["error"]["code"] == "revision_conflict"


def test_project_api_never_returns_another_project(tmp_path: Path):
    first = open_project(tmp_path / "first")
    second = open_project(tmp_path / "second")

    first_response = api_request(first, "GET", "/api/v1/project")
    second_response = api_request(second, "GET", "/api/v1/project")

    assert first_response.json["project_id"] == first.project_id
    assert second_response.json["project_id"] == second.project_id
    assert first_response.json["project_id"] != second_response.json["project_id"]


def test_contract_is_immutable_and_optimistic(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "契约", "body": "正文"}).json["chapter"]
    first = api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}/contract", {
        "expected_contract_revision_id": None,
        "contract": {"goal": "找到真相", "conflicts": ["时间限制"]},
    })
    assert first.status == 200
    contract_id = first.json["contract_revision"]["id"]
    read = api_request(session, "GET", f"/api/v1/chapters/{chapter['id']}/contract")
    assert read.status == 200 and read.json["contract_revision"]["contract"]["goal"] == "找到真相"
    stale = api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}/contract", {
        "expected_contract_revision_id": None,
        "contract": {"goal": "错误覆盖"},
    })
    assert stale.status == 409 and stale.json["error"]["code"] == "contract_revision_conflict"
    second = api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}/contract", {
        "expected_contract_revision_id": contract_id,
        "contract": {"goal": "找到出口"},
    })
    assert second.status == 200 and second.json["contract_revision"]["id"] != contract_id
