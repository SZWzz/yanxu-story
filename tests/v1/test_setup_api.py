from pathlib import Path

from storyos.api.http import api_request
from storyos.storage.db import open_project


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


def test_setup_associations_keep_stable_entity_ids_across_draft_and_completion(tmp_path: Path):
    session = open_project(tmp_path / "stable-setup", title="Untitled")
    draft = {
        "story_profile": {"premise": "A late letter", "pov": "Lin"},
        "characters": [
            {"name": "Lin", "role": "protagonist"},
            {"name": "Gu", "role": "opponent"},
        ],
        "relations": [],
        "world_anchor": {},
        "first_chapter": {"title": "The Letter", "objective": "find sender"},
    }

    staged = api_request(session, "PUT", "/api/v1/setup", {"current_step": 2, "draft": draft})

    assert staged.status == 200
    staged_characters = staged.json["setup"]["draft"]["characters"]
    ids = {character["name"]: character["entity_id"] for character in staged_characters}
    assert all(ids.values())

    reloaded = api_request(session, "GET", "/api/v1/setup")
    reloaded_characters = reloaded.json["setup"]["draft"]["characters"]
    assert {character["name"]: character["entity_id"] for character in reloaded_characters} == ids

    completed_draft = staged.json["setup"]["draft"]
    completed_draft["relations"] = [{"from_entity_id": ids["Lin"], "to_entity_id": ids["Gu"], "type": "suspects"}]
    completed_draft["first_chapter"] = {"title": "The Letter", "objective": "find sender", "pov_entity_id": ids["Lin"]}
    completed = api_request(session, "PUT", "/api/v1/setup", {"current_step": 4, "status": "completed", "draft": completed_draft})

    assert completed.status == 200
    saved_relation = completed.json["setup"]["draft"]["relations"][0]
    assert saved_relation["from_entity_id"] == ids["Lin"]
    assert saved_relation["to_entity_id"] == ids["Gu"]
    assert completed.json["setup"]["draft"]["first_chapter"]["pov_entity_id"] == ids["Lin"]
    assert completed.json["materialized"] == {"characters": 0, "relations": 1}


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
