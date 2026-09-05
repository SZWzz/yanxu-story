from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_manual_canon_writes_entities_relations_and_facts(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first = api_request(session, "POST", "/api/v1/entities", {"name": "Lin", "type": "character", "definition": "author"})
    second = api_request(session, "POST", "/api/v1/entities", {"name": "Harbor", "type": "location"})

    assert first.status == 201
    assert second.status == 201
    relation = api_request(
        session,
        "POST",
        "/api/v1/relations",
        {"from": "Lin", "to": "Harbor", "type": "returns", "valid_from": 1, "source_ref": "chapter-1#p1"},
    )
    fact = api_request(
        session,
        "POST",
        "/api/v1/facts",
        {"subject": "Lin", "predicate": "knows", "object": "Harbor", "valid_from": 1, "source_ref": "chapter-1"},
    )

    assert relation.status == 201
    assert relation.json["relation"]["status"] == "canon"
    assert fact.status == 201
    assert fact.json["fact"]["status"] == "proposed"
    graph = api_request(session, "GET", "/api/v1/graph").json
    assert len(graph["nodes"]) == 2
    assert len(graph["edges"]) == 1
    assert graph["edges"][0]["source_refs"] == ["chapter-1#p1"]
    assert graph["edges"][0]["evidence_status"] == "supported"


def test_manual_canon_rejects_duplicate_entities_and_unknown_relation_endpoints(tmp_path: Path):
    session = open_project(tmp_path / "book")
    assert api_request(session, "POST", "/api/v1/entities", {"name": "Lin", "type": "character"}).status == 201
    duplicate = api_request(session, "POST", "/api/v1/entities", {"name": "Lin", "type": "character"})
    missing = api_request(session, "POST", "/api/v1/relations", {"from": "Lin", "to": "Missing", "type": "knows"})

    assert duplicate.status == 409
    assert duplicate.json["error"]["code"] == "revision_conflict"
    assert missing.status == 404
    assert missing.json["error"]["code"] == "not_found"
