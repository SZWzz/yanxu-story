from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_setup_is_persisted_and_materializes_initial_canon(tmp_path: Path):
    session = open_project(tmp_path / "book", title="Untitled")
    payload = {
        "project_title": "Fog Harbor Letter",
        "template_id": "mystery",
        "current_step": 4,
        "status": "completed",
        "draft": {
            "story_profile": {"premise": "A late letter", "pov": "Lin"},
            "characters": [
                {"name": "Lin", "role": "protagonist", "want": "find sender"},
                {"name": "Gu", "role": "opponent", "secret": "hides old case"},
            ],
            "relations": [{"from": "Lin", "to": "Gu", "type": "suspects"}],
            "world_anchor": {},
            "first_chapter": {"title": "The Letter", "objective": "find sender"},
        },
    }

    response = api_request(session, "PUT", "/api/v1/setup", payload)

    assert response.status == 200
    assert response.json["project"]["title"] == "Fog Harbor Letter"
    assert response.json["setup"]["status"] == "completed"
    assert response.json["setup"]["needs_onboarding"] is False
    assert response.json["materialized"] == {"characters": 2, "relations": 1}

    state = api_request(session, "GET", "/api/v1/setup")
    assert state.status == 200
    assert state.json["setup"]["draft"]["story_profile"]["premise"] == "A late letter"

    graph = api_request(session, "GET", "/api/v1/graph").json
    assert {node["name"] for node in graph["nodes"]} == {"Lin", "Gu"}
    assert len(graph["edges"]) == 1


def test_setup_rejects_unknown_template_without_mutating_project(tmp_path: Path):
    session = open_project(tmp_path / "book", title="Original")

    response = api_request(session, "PUT", "/api/v1/setup", {"template_id": "missing", "draft": {}})

    assert response.status == 422
    project = api_request(session, "GET", "/api/v1/project").json
    assert project["title"] == "Original"
    setup = api_request(session, "GET", "/api/v1/setup").json["setup"]
    assert setup["status"] == "not_started"


def test_create_chapter_persists_lite_contract_fields(tmp_path: Path):
    session = open_project(tmp_path / "contracts")
    response = api_request(
        session,
        "POST",
        "/api/v1/chapters",
        {"title": "First", "pov": "Lin", "contract": {"objective": "Find the sender", "forbidden": "Reveal the secret"}},
    )

    assert response.status == 201
    chapter = api_request(session, "GET", "/api/v1/chapters/" + response.json["chapter"]["id"])
    assert chapter.status == 200
    assert chapter.json["chapter"]["contract"]["objective"] == "Find the sender"
