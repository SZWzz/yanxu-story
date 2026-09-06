"""Slice 1 测试: 项目与章节编辑 (测试优先)。"""
from pathlib import Path

import pytest

from storyos_legacy import project_store as ps


def test_create_chapter_writes_markdown_with_frontmatter(tmp_path):
    """给定空项目, 创建章节后应生成带 frontmatter 的 Markdown 文件。"""
    root = tmp_path / "my-novel"
    ps.create_project(root, title="测试小说")

    ch = ps.create_chapter(root, title="雨夜来客", pov="林昭")

    assert ch["id"] == "ch-001"
    md = root / "chapters" / "001.md"
    assert md.exists()
    text = md.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "id: ch-001" in text
    assert "title: 雨夜来客" in text
    assert "pov: 林昭" in text
    assert "status: draft" in text

    # 第二章递增分配, 不复用序号
    ch2 = ps.create_chapter(root, title="第二章")
    assert ch2["id"] == "ch-002"
    assert (root / "chapters" / "002.md").exists()


def test_save_then_read_roundtrip_identical(tmp_path):
    """保存正文后重新读取, 内容应完全一致。"""
    root = tmp_path / "my-novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜来客", pov="林昭")

    body = "章节正文写在这里。\n\n第二段, 含标点: “引号”、—破折号。\n"
    ps.save_chapter(root, "ch-001", title="雨夜来客·改", pov="顾宁",
                    status="draft", body=body)

    loaded = ps.read_chapter(root, "ch-001")
    assert loaded["body"] == body
    assert loaded["title"] == "雨夜来客·改"
    assert loaded["pov"] == "顾宁"

    # 项目重开后列表仍可读
    listed = ps.list_chapters(root)
    assert listed == [{"id": "ch-001", "title": "雨夜来客·改", "pov": "顾宁", "status": "draft"}]


def test_save_rejects_wrong_id_and_missing_chapter(tmp_path):
    root = tmp_path / "my-novel"
    ps.create_project(root)
    ps.create_chapter(root, title="一")
    with pytest.raises(ps.ProjectError):
        ps.save_chapter(root, "ch-009", title="x", pov="", status="draft", body="")
    # 篡改 frontmatter id 后保存必须被拒绝
    md = root / "chapters" / "001.md"
    md.write_text(md.read_text(encoding="utf-8").replace("id: ch-001", "id: ch-099"),
                  encoding="utf-8")
    with pytest.raises(ps.ProjectError):
        ps.save_chapter(root, "ch-001", title="x", pov="", status="draft", body="")


def test_chapter_contract_roundtrip(tmp_path):
    root = tmp_path / "my-novel"
    ps.create_project(root)
    ps.create_chapter(
        root, title="第一章", pov="林昭",
        objective="发现顾宁隐瞒身份", forbidden="林昭不能知道真相",
    )

    loaded = ps.read_chapter(root, "ch-001")
    assert loaded["objective"] == "发现顾宁隐瞒身份"
    assert loaded["forbidden"] == "林昭不能知道真相"
