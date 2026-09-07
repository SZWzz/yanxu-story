from pathlib import Path
import json

from storyos.api.http import api_request
from storyos.ai.provider import FakeProvider, UnconfiguredProvider
from storyos.jobs.service import get_job
from storyos.jobs.worker import run_once
from storyos.storage.db import open_project


def test_entity_catalog_search_and_stable_relation_contract(tmp_path: Path):
    session = open_project(tmp_path / "story")
    character = api_request(
        session,
        "POST",
        "/api/v1/entities",
        {
            "name": "顾宁",
            "type": "character",
            "definition": "港务会的线人",
            "aliases": ["宁姐"],
        },
    )
    faction = api_request(
        session,
        "POST",
        "/api/v1/entities",
        {"name": "港务会", "type": "faction", "definition": "控制雾港航线的组织"},
    )

    assert character.status == 201
    assert faction.status == 201
    character_id = character.json["entity"]["id"]
    faction_id = faction.json["entity"]["id"]

    catalog = api_request(session, "GET", "/api/v1/entity-types")
    assert catalog.status == 200
    assert {item["id"] for item in catalog.json["entity_types"]} >= {"character", "faction", "world_rule", "term"}

    search = api_request(session, "GET", "/api/v1/entities?query=宁姐&types=character&status=active")
    assert search.status == 200
    assert [item["id"] for item in search.json["entities"]] == [character_id]
    assert search.json["entities"][0]["matched_by"] == "alias"

    relation = api_request(
        session,
        "POST",
        "/api/v1/relations",
        {
            "from_entity_id": character_id,
            "to_entity_id": faction_id,
            "relation_type": "informant_of",
            "direction": "directed",
            "status": "secret",
            "visibility": "pov-limited",
            "valid_from": 2,
            "valid_to": 8,
            "source_ref": "chapter-2#p4",
        },
    )
    assert relation.status == 201
    saved = relation.json["relation"]
    assert saved["from_entity_id"] == character_id
    assert saved["to_entity_id"] == faction_id
    assert saved["direction"] == "directed"
    assert saved["status"] == "secret"
    assert saved["visibility"] == "pov-limited"
    assert saved["source"]["ref"] == "chapter-2#p4"
    assert saved["revision_id"]

    listed = api_request(session, "GET", f"/api/v1/relations?from_id={character_id}&types=informant_of")
    assert listed.status == 200
    assert listed.json["relations"][0]["id"] == saved["id"]
    assert listed.json["relations"][0]["from"]["id"] == character_id
    assert listed.json["relations"][0]["to"]["id"] == faction_id


def test_entity_archive_and_relation_validation_are_project_scoped(tmp_path: Path):
    first = open_project(tmp_path / "first")
    second = open_project(tmp_path / "second")
    a = api_request(first, "POST", "/api/v1/entities", {"name": "同名", "type": "character"}).json["entity"]
    b = api_request(first, "POST", "/api/v1/entities", {"name": "组织", "type": "faction"}).json["entity"]
    foreign = api_request(second, "POST", "/api/v1/entities", {"name": "外部", "type": "character"}).json["entity"]

    archived = api_request(first, "PATCH", f"/api/v1/entities/{a['id']}", {"status": "archived"})
    assert archived.status == 200
    assert archived.json["entity"]["status"] == "archived"
    assert api_request(first, "GET", f"/api/v1/entities?status=active").json["entities"] == [
        {**b, "project_id": first.project_id, "status": "active", "matched_by": None}
    ]

    cross_project = api_request(
        first,
        "POST",
        "/api/v1/relations",
        {"from_entity_id": foreign["id"], "to_entity_id": b["id"], "relation_type": "member_of"},
    )
    assert cross_project.status == 404
    assert cross_project.json["error"]["code"] == "not_found"

    invalid_time = api_request(
        first,
        "POST",
        "/api/v1/relations",
        {"from_entity_id": b["id"], "to_entity_id": b["id"], "relation_type": "member_of", "valid_from": 9, "valid_to": 2},
    )
    assert invalid_time.status == 422
    assert invalid_time.json["error"]["code"] == "invalid_payload"


def test_facts_and_chapter_pov_can_reference_stable_entity_ids(tmp_path: Path):
    session = open_project(tmp_path / "references")
    character = api_request(session, "POST", "/api/v1/entities", {"name": "沈遥", "type": "character"}).json["entity"]
    faction = api_request(session, "POST", "/api/v1/entities", {"name": "灯塔会", "type": "faction"}).json["entity"]

    chapter = api_request(
        session,
        "POST",
        "/api/v1/chapters",
        {"title": "关系证据", "pov_entity_id": character["id"], "body": "沈遥知道灯塔会的秘密。"},
    )
    assert chapter.status == 201
    assert chapter.json["chapter"]["pov_entity_id"] == character["id"]
    assert chapter.json["chapter"]["pov"] == "沈遥"

    fact = api_request(
        session,
        "POST",
        "/api/v1/facts",
        {
            "subject_id": character["id"],
            "object_id": faction["id"],
            "predicate": "is_informant_of",
            "valid_from": 1,
            "source_ref": "chapter-1#p1",
        },
    )
    assert fact.status == 201
    assert fact.json["fact"]["subject_entity_id"] == character["id"]
    assert fact.json["fact"]["object_entity_id"] == faction["id"]
    assert fact.json["fact"]["subject"] == "沈遥"
    assert fact.json["fact"]["object"] == "灯塔会"

    references = api_request(session, "GET", f"/api/v1/entities/{character['id']}/references")
    assert references.status == 200
    assert references.json["references"][0]["id"] == fact.json["fact"]["id"]


def test_deterministic_relationship_validation_reports_invalid_imports_and_stale_runs(tmp_path: Path):
    session = open_project(tmp_path / "validation")
    person = api_request(session, "POST", "/api/v1/entities", {"name": "顾宁", "type": "character"}).json["entity"]
    faction = api_request(session, "POST", "/api/v1/entities", {"name": "港务会", "type": "faction"}).json["entity"]
    valid = api_request(
        session,
        "POST",
        "/api/v1/relations",
        {"from_entity_id": person["id"], "to_entity_id": faction["id"], "relation_type": "member_of", "valid_from": 1},
    )
    assert valid.status == 201
    with session.transaction() as connection:
        connection.execute(
            "INSERT INTO relations (id, project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status) VALUES ('relation-imported-invalid', ?, ?, ?, 'member_of', 8, 2, 'active')",
            (session.project_id, person["id"], person["id"]),
        )

    analysis = api_request(session, "POST", "/api/v1/story-settings/validate", {})
    assert analysis.status == 200
    assert analysis.json["analysis"]["status"] == "completed"
    assert any(item["code"] == "relation_endpoint_type_mismatch" for item in analysis.json["findings"])
    assert any(item["code"] == "relation_time_range_invalid" for item in analysis.json["findings"])

    created = api_request(session, "POST", "/api/v1/entities", {"name": "新对象", "type": "term"})
    assert created.status == 201
    runs = api_request(session, "GET", "/api/v1/story-settings/analyses")
    assert runs.status == 200
    assert runs.json["analyses"][0]["status"] == "stale"


def test_structured_profiles_participants_and_stable_proposals(tmp_path: Path):
    session = open_project(tmp_path / "structured")
    person = api_request(
        session,
        "POST",
        "/api/v1/entities",
        {
            "name": "顾宁",
            "type": "character",
            "profile": {"motivation": "找到失踪的妹妹", "knowledge_boundary": "不知道灯塔会的真相"},
        },
    ).json["entity"]
    location = api_request(session, "POST", "/api/v1/entities", {"name": "封存库", "type": "location"}).json["entity"]
    assert person["profile"]["motivation"] == "找到失踪的妹妹"

    updated = api_request(session, "PATCH", f"/api/v1/entities/{person['id']}", {"profile": {"motivation": "保护妹妹"}})
    assert updated.status == 200
    assert updated.json["entity"]["profile"]["motivation"] == "保护妹妹"

    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "封存库", "body": "", "pov_entity_id": person["id"]}).json["chapter"]
    participant = api_request(
        session,
        "POST",
        f"/api/v1/chapters/{chapter['id']}/participants",
        {"entity_id": location["id"], "role": "setting", "source_ref": f"{chapter['id']}#p1"},
    )
    assert participant.status == 201
    listed_participants = api_request(session, "GET", f"/api/v1/chapters/{chapter['id']}/participants")
    assert listed_participants.status == 200
    assert listed_participants.json["participants"][0]["entity_id"] == location["id"]

    fact_proposal = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {
            "proposal_type": "fact",
            "payload": {"subject_entity_id": person["id"], "predicate": "enters", "object_entity_id": location["id"]},
            "input_revision": chapter["current_revision_id"],
        },
    )
    assert fact_proposal.status == 201
    assert fact_proposal.json["proposal"]["payload"]["subject"] == "顾宁"
    assert fact_proposal.json["proposal"]["payload"]["object"] == "封存库"


def test_story_settings_ai_analysis_is_durable_and_explicit_on_provider_failure(tmp_path: Path):
    session = open_project(tmp_path / "analysis-job")
    queued = api_request(
        session,
        "POST",
        "/api/v1/story-settings/analyses",
        {"idempotency_key": "analysis-1"},
    )
    assert queued.status == 202
    analysis = queued.json["analysis"]
    job = queued.json["job"]
    assert analysis["status"] == "queued"
    assert job["task"] == "story.settings.analyze"

    provider_output = json.dumps({"findings": [{"code": "knowledge_uncertain", "severity": "warning", "message": "证据不足", "source": {"chapter_id": "chapter-1"}}]}, ensure_ascii=False)
    assert run_once(session, worker_id="analysis-worker", provider=FakeProvider(provider_output)) is True
    assert get_job(session, job["id"]).status == "succeeded"
    completed = api_request(session, "GET", "/api/v1/story-settings/analyses").json["analyses"][0]
    assert completed["status"] == "completed"
    assert completed["findings"][0]["code"] == "knowledge_uncertain"

    unavailable = api_request(session, "POST", "/api/v1/story-settings/analyses", {"idempotency_key": "analysis-2"})
    assert unavailable.status == 202
    assert run_once(session, worker_id="analysis-unavailable", provider=UnconfiguredProvider()) is True
    failed = api_request(session, "GET", "/api/v1/story-settings/analyses").json["analyses"][0]
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "provider_unavailable"


def test_plot_threads_keep_stable_entity_references_and_schema_migration_keeps_a_backup(tmp_path: Path):
    session = open_project(tmp_path / "thread-refs")
    entity = api_request(session, "POST", "/api/v1/entities", {"name": "潮汐表", "type": "item"}).json["entity"]
    thread = api_request(session, "POST", "/api/v1/threads", {"payload": {"title": "潮汐表伏笔", "entity_ids": [entity["id"]]}})
    assert thread.status == 201
    assert thread.json["thread"]["payload"]["entity_ids"] == [entity["id"]]

    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir()
    import sqlite3

    connection = sqlite3.connect(legacy_root / "storyos.db")
    try:
        connection.execute("CREATE TABLE project_meta (project_id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL, workspace_revision INTEGER NOT NULL DEFAULT 0)")
        connection.execute("INSERT INTO project_meta (project_id, schema_version) VALUES ('project-legacy', 3)")
        connection.commit()
    finally:
        connection.close()
    open_project(legacy_root)
    assert list((legacy_root / "migration-backups").glob("storyos-schema-3-to-4-*.db"))
