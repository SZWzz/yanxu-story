from fastapi.testclient import TestClient

from backend import main


def test_story_api_keeps_proposals_reviewable(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    project = client.get("/api/story/project")
    assert project.status_code == 200
    assert project.json()["id"] == "default"
    relation_types = client.get("/api/story/relation-types")
    assert relation_types.status_code == 200
    assert {item["id"] for item in relation_types.json()["relation_types"]} >= {"romantic", "hostile_to"}

    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Luna", "summary": "Keeps the map."},
    )
    archive = client.post(
        "/api/story/entities",
        json={"kind": "organization", "name": "The Archive"},
    )
    assert luna.status_code == archive.status_code == 200

    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna.json()["id"],
            "target_entity_id": archive.json()["id"],
            "relation_type": "hostile_to",
            "status": "disputed",
            "valid_from": "2026-01-01",
            "visibility": "pov-limited",
            "source": "author",
            "confidence": "confirmed",
            "revision_id": "settings:1",
        },
    )
    assert relationship.status_code == 200
    assert relationship.json()["status"] == "disputed"
    assert relationship.json()["visibility"] == "pov-limited"
    assert relationship.json()["revision_id"] == "settings:1"

    proposal = client.post(
        "/api/story/proposals",
        json={
            "kind": "relationship_candidate",
            "payload": {"relation_type": "trusts"},
            "source_revision": "chapter-1:2",
        },
    )
    assert proposal.status_code == 200
    assert proposal.json()["status"] == "pending"
    assert client.get("/api/story/proposals?status=pending").json()["proposals"]

    accepted = client.patch(
        f"/api/story/proposals/{proposal.json()['id']}",
        json={"status": "accepted"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"


def test_story_api_exposes_entity_options_and_diagnostics(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "顾宁", "aliases": ["Luna"], "summary": "灯塔地图的保管人"},
    ).json()
    archive = client.post(
        "/api/story/entities",
        json={"kind": "organization", "name": "灯塔会"},
    ).json()

    types = client.get("/api/story/entity-types")
    assert types.status_code == 200
    assert {item["id"] for item in types.json()["entity_types"]} >= {"character", "organization"}

    options = client.get("/api/story/entities", params={"q": "luna", "limit": 10})
    assert options.status_code == 200
    assert options.json()["options"][0]["id"] == luna["id"]
    assert client.get(f"/api/story/entities/{luna['id']}").json()["name"] == "顾宁"

    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna["id"],
            "target_entity_id": archive["id"],
            "relation_type": "member_of",
        },
    )
    assert relationship.status_code == 200
    diagnostics = client.get("/api/story/diagnostics")
    assert diagnostics.status_code == 200
    assert diagnostics.json()["diagnostics"][0]["code"] == "insufficient_evidence"

    updated = client.patch(
        f"/api/story/relationships/{relationship.json()['id']}",
        json={
            "expected_revision_id": "initial",
            "status": "ended",
            "valid_to": "2030-01-01",
            "revision_id": "settings:2",
            "evidence": [{"source": "chapter-3.md", "quote": "They parted."}],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "ended"
    assert updated.json()["revision_id"] == "settings:2"

    conflict = client.patch(
        f"/api/story/relationships/{relationship.json()['id']}",
        json={"expected_revision_id": "initial", "status": "active", "revision_id": "settings:3"},
    )
    assert conflict.status_code == 400
    assert "revision conflict" in conflict.json()["detail"]


def test_story_api_rejects_incompatible_relation_endpoints(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    character = client.post("/api/story/entities", json={"kind": "character", "name": "Luna"}).json()
    organization = client.post("/api/story/entities", json={"kind": "organization", "name": "灯塔会"}).json()

    response = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": organization["id"],
            "target_entity_id": character["id"],
            "relation_type": "romantic",
        },
    )
    assert response.status_code == 400
    assert "endpoint kinds" in response.json()["detail"]


def test_story_api_round_trips_structured_evidence(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    luna = client.post("/api/story/entities", json={"kind": "character", "name": "Luna"}).json()
    mira = client.post("/api/story/entities", json={"kind": "character", "name": "Mira"}).json()

    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna["id"],
            "target_entity_id": mira["id"],
            "relation_type": "friend",
            "evidence": [{
                "source": " chapter-1.md ",
                "locator": " paragraph:3 ",
                "quote": " They shared the map. ",
            }],
        },
    )
    assert relationship.status_code == 200
    assert relationship.json()["evidence"] == [{
        "source": "chapter-1.md",
        "locator": "paragraph:3",
        "quote": "They shared the map.",
    }]

    invalid = client.patch(
        f"/api/story/relationships/{relationship.json()['id']}",
        json={
            "expected_revision_id": "initial",
            "evidence": [{"quote": "A source is missing."}],
        },
    )
    assert invalid.status_code == 400
    assert "evidence source" in invalid.json()["detail"]


def test_story_api_can_checkpoint_and_restore_story_state(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Luna", "summary": "Before"},
    ).json()
    checkpoint = client.post("/api/story/commits", json={"message": "Initial story state"})
    assert checkpoint.status_code == 200

    updated = client.patch(
        f"/api/story/entities/{luna['id']}",
        json={"summary": "After"},
    )
    assert updated.status_code == 200
    restored = client.post(f"/api/story/commits/{checkpoint.json()['id']}/restore", json={})
    assert restored.status_code == 200
    assert restored.json()["commit"]["message"] == f"Restore {checkpoint.json()['id']}"
    assert client.get(f"/api/story/entities/{luna['id']}").json()["summary"] == "Before"


def test_story_api_can_create_and_open_a_project(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story", "description": "Separate manuscript."},
    )
    assert created.status_code == 200
    assert created.json()["id"] == "alpha"
    # Project discovery is now read-only: creating alpha must not manufacture
    # the legacy default placeholder as a second visible project.
    assert {project["id"] for project in client.get("/api/story/projects").json()["projects"]} == {"alpha"}

    luna = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "Luna"},
    )
    assert luna.status_code == 200
    assert client.get("/api/story/project?project_id=alpha").json()["name"] == "Alpha story"
    assert client.get("/api/story/entities?project_id=default").json()["entities"] == []
    assert client.get("/api/story/entities?project_id=alpha").json()["entities"][0]["name"] == "Luna"


def test_story_project_catalog_keeps_implicit_default_unclaimed_until_author_claims_it(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    # Legacy callers can still materialize the compatibility default, but the
    # project catalog must not present it as an author-created project.
    legacy_default = client.get("/api/story/project")
    assert legacy_default.status_code == 200
    assert legacy_default.json()["id"] == "default"
    created = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Legacy character"},
    )
    assert created.status_code == 200

    catalog = client.get("/api/story/projects")
    assert catalog.status_code == 200
    assert catalog.json()["projects"] == []
    assert [item["id"] for item in catalog.json()["unclaimed_projects"]] == ["default"]

    claimed = client.post(
        "/api/story/projects/default/claim",
        json={"name": "灯塔之后", "description": "认领旧故事数据"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["name"] == "灯塔之后"
    assert claimed.json()["is_implicit"] in (False, 0)

    catalog = client.get("/api/story/projects").json()
    assert [item["id"] for item in catalog["projects"]] == ["default"]
    assert catalog["unclaimed_projects"] == []


def test_locale_catalog_marks_storyide_fallback_surfaces():
    client = TestClient(main.app)

    response = client.get("/api/locales")
    assert response.status_code == 200
    locales = {locale["code"]: locale for locale in response.json()["locales"]}
    assert locales["en-US"]["storyide_ready"] is True
    assert locales["en-US"]["storyide_fallback"] is False
    assert locales["zh-CN"]["storyide_ready"] is True
    assert locales["zh-CN"]["storyide_fallback"] is False
    assert locales["de-DE"]["storyide_ready"] is False
    assert locales["de-DE"]["storyide_fallback"] is True


def test_story_api_exposes_read_only_checkpoint_diff(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Luna", "summary": "Before"},
    ).json()
    checkpoint = client.post("/api/story/commits", json={"message": "Initial"}).json()
    client.patch(
        f"/api/story/entities/{luna['id']}",
        json={"summary": "After"},
    )

    response = client.get(f"/api/story/commits/{checkpoint['id']}/diff")
    assert response.status_code == 200
    assert response.json()["entities"]["changed"][0]["after"]["summary"] == "After"


def test_project_document_roots_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    )
    assert created.status_code == 200

    note = client.post(
        "/api/notes/chapters%2Fopening.md?project_id=alpha",
        json={"content": "Luna enters the archive."},
    )
    assert note.status_code == 200
    assert client.get("/api/notes?project_id=alpha").json()["notes"][0]["path"] == "chapters/opening.md"
    assert client.get("/api/notes?project_id=default").json()["notes"] == []


def test_project_document_indexes_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200

    assert client.post(
        "/api/notes/alpha.md?project_id=alpha",
        json={"content": "---\ntags: [alpha]\n---\n\nLuna enters the archive."},
    ).status_code == 200
    assert client.post(
        "/api/notes/default.md?project_id=default",
        json={"content": "---\ntags: [default]\n---\n\nMira enters the garden."},
    ).status_code == 200

    alpha_tags = client.get("/api/tags?project_id=alpha").json()["tags"]
    default_tags = client.get("/api/tags?project_id=default").json()["tags"]
    assert alpha_tags == {"alpha": 1}
    assert default_tags == {"default": 1}

    alpha_search = client.get("/api/search", params={"q": "archive", "project_id": "alpha"})
    default_search = client.get("/api/search", params={"q": "archive", "project_id": "default"})
    assert [item["path"] for item in alpha_search.json()["results"]] == ["alpha.md"]
    assert default_search.json()["results"] == []

    shared = client.post("/api/share/alpha.md?project_id=alpha", json={"theme": "light"})
    assert shared.status_code == 200
    token = shared.json()["token"]
    assert "project_id=alpha" in shared.json()["url"]
    assert client.get(f"/share/{token}?project_id=alpha").status_code == 200
    assert client.get(f"/share/{token}").status_code == 404
