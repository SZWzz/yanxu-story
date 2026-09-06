"""Lite 文件项目导入：目标目录写入，源目录保持不变。"""

import json
from pathlib import Path

from storyos_legacy import project_store as legacy_store
from storyos_legacy import story_index as legacy_index
from storyos.projects.legacy_import import import_legacy


def test_import_legacy_preserves_chapters_and_reports_missing_sources(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "v1"
    legacy_store.create_project(source, title="雨夜")
    legacy_store.create_chapter(source, title="雨夜来客", pov="林昭")
    legacy_store.save_chapter(
        source,
        "ch-001",
        title="雨夜来客",
        pov="林昭",
        status="draft",
        body="第一段🙂\r\n\r\n第二段",
    )
    legacy_index.add_entity(source, name="林昭", type="character", definition="调查员")
    (source / ".storyos").mkdir()
    (source / ".storyos" / "settings.json").write_text(
        json.dumps({"api_key": "do-not-copy"}), encoding="utf-8"
    )

    report = import_legacy(source, target)

    assert report.status == "ready"
    assert report.imported_chapters == 1
    assert (target / "storyos.db").exists()
    assert "do-not-copy" not in "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in target.rglob("*")
        if p.is_file() and p.suffix in {".json", ".md", ".txt"}
    )

    with (target / "migration-report.json").open(encoding="utf-8") as handle:
        saved = json.load(handle)
    assert saved["schema_version"] == 1
    assert saved["source_project_sha256"]
    assert (source / "chapters" / "001.md").read_bytes().endswith(
        "第一段🙂\r\n\r\n第二段".encode("utf-8")
    )


def test_import_is_idempotent_for_same_source_manifest(tmp_path: Path):
    source = tmp_path / "legacy"
    target = tmp_path / "v1"
    legacy_store.create_project(source)

    first = import_legacy(source, target)
    second = import_legacy(source, target)

    assert first.import_id == second.import_id
    assert second.created_objects == first.created_objects
