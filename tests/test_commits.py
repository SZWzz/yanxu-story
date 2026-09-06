"""Slice 5 测试: 正典提交、快照与回滚。"""
import json

import pytest

from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si
from storyos_legacy import auditor, commits


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("STORYOS_API_KEY", raising=False)
    root = tmp_path / "my-novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜来客", pov="林昭")
    ps.save_chapter(root, "ch-001", title="雨夜来客", pov="林昭",
                    status="draft", body="初稿正文。")
    si.add_entity(root, name="林昭", type="character")
    return root


def test_commit_creates_immutable_snapshot(project):
    """提交后生成不可变快照, 含正文哈希、契约哈希和审核结果。"""
    from storyos_legacy import cards
    cards.save_contract(project, chapter_id="ch-001", pov="林昭",
                        objective="建立人物", forbidden=[])
    report = auditor.audit(project, chapter_id="ch-001", use_llm=False)
    manifest = commits.commit(project, chapter_id="ch-001", audit_report=report)

    snap = project / "snapshots" / manifest["id"]
    assert (snap / "chapters" / "001.md").exists()
    assert (snap / "canon" / "entities.json").exists()
    assert "chapters/001.md" in manifest["file_hashes"]
    assert manifest["contract_hashes"]  # 契约哈希
    assert manifest["audit"]["findings"] == len(report["findings"])

    # 快照不可变: 后续修改正文不影响快照
    ps.save_chapter(project, "ch-001", title="雨夜来客", pov="林昭",
                    status="draft", body="改动后的正文。")
    assert "初稿正文。" in (snap / "chapters" / "001.md").read_text(encoding="utf-8")


def test_commit_promotes_proposed_facts(project):
    si.add_fact(project, subject="顾宁", predicate="受伤部位", object="左臂",
                valid_from=1, status="proposed")
    commits.commit(project, chapter_id="ch-001")
    assert si.list_facts(project)[0]["status"] == "canon"


def test_rollback_keeps_snapshots_and_moves_pointer(project):
    """回滚不删除原快照, 只改变当前工作指针。"""
    m1 = commits.commit(project, chapter_id="ch-001")
    ps.save_chapter(project, "ch-001", title="雨夜来客", pov="林昭",
                    status="draft", body="改动后的正文。")

    result = commits.rollback(project, snapshot_id=m1["id"])

    assert result["snapshots_kept"] == 1
    assert (project / "snapshots" / m1["id"]).exists()  # 快照保留
    assert ps.read_chapter(project, "ch-001")["body"] == "初稿正文。"
    proj = json.loads((project / "project.json").read_text(encoding="utf-8"))
    assert proj["head_snapshot"] == m1["id"]
    with pytest.raises(commits.CommitError):
        commits.rollback(project, snapshot_id="snap-999")


def test_state_readable_after_restart(project):
    """服务重启后仍能读取项目状态 (重新打开目录即可)。"""
    m1 = commits.commit(project, chapter_id="ch-001")
    reopened = ps.open_project(project)
    assert reopened["head_snapshot"] == m1["id"]
    assert 1 in reopened["immutable_chapter_nos"]
    assert ps.list_chapters(project)[0]["title"] == "雨夜来客"
    assert commits.list_snapshots(project)[0]["id"] == m1["id"]


def test_export_zip_contains_everything(project):
    commits.commit(project, chapter_id="ch-001")
    out = commits.export_zip(project)
    import zipfile
    names = zipfile.ZipFile(out["path"]).namelist()
    assert "project.json" in names
    assert "chapters/001.md" in names
    assert "canon/entities.json" in names
