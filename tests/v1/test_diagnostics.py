from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_finding_waiver_is_scoped_and_version_bound(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "诊断", "body": "正文"}).json["chapter"]
    audit = api_request(session, "POST", "/api/v1/audits", {"chapter_revision_id": chapter["current_revision_id"], "selected_proposal_ids": []}).json["audit"]
    finding = api_request(session, "POST", f"/api/v1/audits/{audit['id']}/findings", {"rule_id": "demo", "rule_version": "1", "severity": "warning", "message": "需要确认"})
    assert finding.status == 201
    waiver = api_request(session, "POST", f"/api/v1/findings/{finding.json['finding']['id']}/waivers", {"scope": "chapter", "reason": "作者确认保留"})
    assert waiver.status == 201 and waiver.json["waiver"]["input_revision"] == chapter["current_revision_id"]
