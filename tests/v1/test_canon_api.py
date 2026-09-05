from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_proposal_audit_commit_api_requires_explicit_selection(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "确认", "body": "正文"}).json["chapter"]
    p1 = api_request(session, "POST", "/api/v1/proposals", {"proposal_type": "fact", "payload": {"subject": "林", "predicate": "看见", "object": "门"}, "input_revision": chapter["current_revision_id"]}).json["proposal"]
    p2 = api_request(session, "POST", "/api/v1/proposals", {"proposal_type": "fact", "payload": {"subject": "周", "predicate": "喜欢", "object": "雨"}, "input_revision": chapter["current_revision_id"]}).json["proposal"]
    audit = api_request(session, "POST", "/api/v1/audits", {"chapter_revision_id": chapter["current_revision_id"], "selected_proposal_ids": [p1["id"]], "report": {"findings": []}}).json["audit"]
    project = api_request(session, "GET", "/api/v1/project").json
    commit = api_request(session, "POST", "/api/v1/commits", {"chapter_id": chapter["id"], "chapter_revision_id": chapter["current_revision_id"], "audit_id": audit["id"], "selected_proposal_ids": [p1["id"]], "expected_workspace_revision": project["workspace_revision"], "idempotency_key": "commit-1"})
    assert commit.status == 201
    proposals = api_request(session, "GET", "/api/v1/proposals").json["proposals"]
    assert {item["id"]: item["status"] for item in proposals}[p1["id"]] == "accepted"
    assert {item["id"]: item["status"] for item in proposals}[p2["id"]] == "pending"


def test_entity_references_are_project_scoped(tmp_path: Path):
    session = open_project(tmp_path / "references")
    api_request(session, "POST", "/api/v1/chapters", {"title": "引用", "body": "正文"})
    with session.transaction() as connection:
        connection.execute("INSERT INTO entities (id, project_id, entity_type, name) VALUES ('entity-a', ?, 'character', '林')", (session.project_id,))
        connection.execute("INSERT INTO entities (id, project_id, entity_type, name) VALUES ('entity-b', ?, 'character', '周')", (session.project_id,))
        connection.execute("INSERT INTO relations (id, project_id, from_entity_id, to_entity_id, relation_type, source_json) VALUES ('relation-a', ?, 'entity-a', 'entity-b', '怀疑', '{\"chapter_id\":\"ch-1\"}')", (session.project_id,))

    response = api_request(session, "GET", "/api/v1/entities/entity-a/references")

    assert response.status == 200
    assert response.json["entity"]["name"] == "林"
    assert response.json["references"][0]["label"] == "林 → 周 · 怀疑"
def test_entity_references_can_be_filtered_to_a_chapter_revision(tmp_path: Path):
    session = open_project(tmp_path / "revision-references")
    first = api_request(session, "POST", "/api/v1/chapters", {"title": "one", "body": "one"}).json["chapter"]
    second = api_request(session, "POST", "/api/v1/chapters", {"title": "two", "body": "two"}).json["chapter"]
    with session.transaction() as connection:
        connection.execute("INSERT INTO entities (id, project_id, entity_type, name) VALUES ('entity-ref', ?, 'character', 'Lin')", (session.project_id,))
        connection.execute("INSERT INTO facts (id, project_id, subject, predicate, object, source_json) VALUES ('fact-one', ?, 'Lin', 'saw', 'one', ?)", (session.project_id, '{"chapter_revision_id":"%s"}' % first["current_revision_id"]))
        connection.execute("INSERT INTO facts (id, project_id, subject, predicate, object, source_json) VALUES ('fact-two', ?, 'Lin', 'saw', 'two', ?)", (session.project_id, '{"chapter_revision_id":"%s"}' % second["current_revision_id"]))

    response = api_request(session, "GET", "/api/v1/entities/entity-ref/references?chapter_revision_id=" + first["current_revision_id"])

    assert response.status == 200
    assert [item["id"] for item in response.json["references"]] == ["fact-one"]
