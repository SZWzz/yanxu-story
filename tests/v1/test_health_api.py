from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_health_api_reports_real_chapter_count_and_revision_integrity(tmp_path: Path):
    session = open_project(tmp_path / "health")
    created = api_request(session, "POST", "/api/v1/chapters", {"title": "健康检查章节", "body": "正文"})
    assert created.status == 201

    result = api_request(session, "GET", "/api/v1/health")

    assert result.status == 200
    assert result.json["ok"] is True
    assert result.json["chapter_count"] == 1
    assert {check["label"] for check in result.json["checks"]} >= {"引擎", "章节记录", "当前修订"}
    assert all(check["ok"] for check in result.json["checks"])
