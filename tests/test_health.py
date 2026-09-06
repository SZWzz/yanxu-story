import json

from storyos_legacy import health
from storyos_legacy import project_store as ps


def test_health_reports_new_project_as_healthy(tmp_path):
    root = tmp_path / "novel"
    ps.create_project(root)

    report = health.check(root)

    assert report["ok"] is True
    assert report["chapter_count"] == 0
    assert all(item["ok"] for item in report["checks"])


def test_health_reports_corrupt_canon_file(tmp_path):
    root = tmp_path / "novel"
    ps.create_project(root)
    (root / "canon" / "facts.json").write_text("{bad", encoding="utf-8")

    report = health.check(root)

    assert report["ok"] is False
    broken = [item for item in report["checks"] if item["key"] == "canon:facts.json"]
    assert broken and broken[0]["ok"] is False


def test_health_reports_broken_chapter_frontmatter(tmp_path):
    root = tmp_path / "novel"
    ps.create_project(root)
    (root / "chapters" / "001.md").write_text("没有 frontmatter", encoding="utf-8")

    report = health.check(root)

    assert report["ok"] is False
    broken = [item for item in report["checks"] if item["key"] == "chapter:001.md"]
    assert broken and broken[0]["ok"] is False
