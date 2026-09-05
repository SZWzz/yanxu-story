from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_version_diff_shows_revision_changes(tmp_path: Path):
    session = open_project(tmp_path / "diff")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "差异", "body": "旧稿"}).json["chapter"]
    audit = api_request(session, "POST", "/api/v1/audits", {"chapter_revision_id": chapter["current_revision_id"], "report": {"findings": []}}).json["audit"]
    project = api_request(session, "GET", "/api/v1/project").json
    commit = api_request(session, "POST", "/api/v1/commits", {"chapter_id": chapter["id"], "chapter_revision_id": chapter["current_revision_id"], "audit_id": audit["id"], "selected_proposal_ids": [], "expected_workspace_revision": project["workspace_revision"], "idempotency_key": "diff-commit"}).json["commit"]
    api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "body": "新稿"})

    diff = api_request(session, "GET", f"/api/v1/versions/{commit['id']}/diff")

    assert diff.status == 200
    assert diff.json["chapters"][0]["target_revision_id"] == chapter["current_revision_id"]
    assert "-旧稿" in diff.json["chapters"][0]["unified_diff"]
    assert "+新稿" in diff.json["chapters"][0]["unified_diff"]
