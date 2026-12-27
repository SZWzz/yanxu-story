"""全文搜索替换（2026-11-24 创作者缺失功能 3）。

审计发现：有搜索，但**没有跨全书替换**。改人名、改设定名是长篇作者的高频操作。

判据钉的是**中断语义**：写到第 3 篇失败时，前 2 篇已落盘 —— 必须如实报告
「已替换 N 篇，第 N+1 篇失败」，不能报「全部成功」也不能报「全部失败」。
"""

from __future__ import annotations

import pytest

from backend.document_service import DocumentService
from backend.story_state import StoryStateStore


def make_service(tmp_path, documents):
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = DocumentService(store, tmp_path)
    for path, content in documents.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        service.resolve_path(path)
    return service


def test_dry_run_reports_every_hit_without_writing(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "林九把竹篙横在船头。林九听见水底有东西。",
        "第二章.md": "天亮之前，林九走了。",
    })
    before = {path: (tmp_path / path).read_text(encoding="utf-8") for path in ("第一章.md", "第二章.md")}

    report = service.replace_all(find="林九", replace="示例人物", dry_run=True)

    assert report["dry_run"] is True
    assert report["total_hits"] == 3
    assert {row["path"] for row in report["files"]} == {"第一章.md", "第二章.md"}
    # 每处命中带上下文
    first = report["files"][0]
    assert first["hits"], "dry_run 要给出每处命中的上下文"
    assert "context" in first["hits"][0]
    # 没写盘
    for path, content in before.items():
        assert (tmp_path / path).read_text(encoding="utf-8") == content


def test_dry_run_does_not_touch_the_file(tmp_path):
    """`documents` 行没有 `revision_id`（那是章节的概念），所以用内容指纹当证据。"""
    service = make_service(tmp_path, {"第一章.md": "林九在船上。"})
    document = service.resolve_path("第一章.md")
    fingerprint_before = service.current_fingerprint(document["document_id"])

    service.replace_all(find="林九", replace="示例人物", dry_run=True)

    assert service.current_fingerprint(document["document_id"]) == fingerprint_before


def test_a_real_replace_writes_every_file_and_advances_revisions(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "林九把竹篙横在船头。",
        "第二章.md": "天亮之前，林九走了。",
    })
    before = {
        path: service.current_fingerprint(service.resolve_path(path)["document_id"])
        for path in ("第一章.md", "第二章.md")
    }

    report = service.replace_all(find="林九", replace="示例人物", dry_run=False)

    assert report["dry_run"] is False
    assert report["replaced_files"] == 2
    assert "示例人物" in (tmp_path / "第一章.md").read_text(encoding="utf-8")
    assert "示例人物" in (tmp_path / "第二章.md").read_text(encoding="utf-8")
    assert "林九" not in (tmp_path / "第一章.md").read_text(encoding="utf-8")
    for path, fingerprint in before.items():
        after = service.current_fingerprint(service.resolve_path(path)["document_id"])
        assert after != fingerprint, f"{path} 的内容指纹没变"


def test_an_empty_find_is_refused(tmp_path):
    service = make_service(tmp_path, {"第一章.md": "林九在船上。"})
    with pytest.raises(ValueError):
        service.replace_all(find="", replace="示例人物", dry_run=True)


def test_find_equal_to_replace_is_refused(tmp_path):
    service = make_service(tmp_path, {"第一章.md": "林九在船上。"})
    with pytest.raises(ValueError):
        service.replace_all(find="林九", replace="林九", dry_run=True)


def test_a_file_without_hits_is_not_rewritten(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "林九在船上。",
        "第二章.md": "这里没有那个名字。",
    })
    second_id = service.resolve_path("第二章.md")["document_id"]
    second_before = service.current_fingerprint(second_id)

    report = service.replace_all(find="林九", replace="示例人物", dry_run=False)

    assert report["replaced_files"] == 1
    assert service.current_fingerprint(second_id) == second_before, "没命中的文件不该被重写"


def test_a_midway_failure_reports_what_was_already_written(tmp_path, monkeypatch):
    """写到第二篇失败时，第一篇已落盘 —— 必须如实报告，不能报「全部成功」。"""
    service = make_service(tmp_path, {
        "第一章.md": "林九在船上。",
        "第二章.md": "林九走了。",
    })
    original_save = service.save
    calls = {"count": 0}

    def flaky_save(document_id, content, **kwargs):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("disk full")
        return original_save(document_id, content, **kwargs)

    monkeypatch.setattr(service, "save", flaky_save)

    report = service.replace_all(find="林九", replace="示例人物", dry_run=False)

    assert report["replaced_files"] == 1, "第一篇应该已经写进去了"
    assert report["failed_files"] == 1
    assert report["status"] == "partial", "中断必须报 partial，不能报 ok 或 failed"
    assert "示例人物" in (tmp_path / "第一章.md").read_text(encoding="utf-8")


def test_paths_filter_limits_the_scope(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "林九在船上。",
        "第二章.md": "林九走了。",
    })
    report = service.replace_all(find="林九", replace="示例人物", dry_run=True, paths=["第一章.md"])
    assert report["total_hits"] == 1
    assert [row["path"] for row in report["files"]] == ["第一章.md"]


def test_case_insensitive_by_default_and_case_sensitive_when_enabled(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "Alice met alice and ALICE.",
    })
    insensitive = service.replace_all(find="alice", replace="Bob", dry_run=True)
    assert insensitive["total_hits"] == 3

    sensitive = service.replace_all(find="alice", replace="Bob", dry_run=True, case_sensitive=True)
    assert sensitive["total_hits"] == 1

    applied = service.replace_all(find="alice", replace="Bob", dry_run=False, case_sensitive=False)
    assert applied["replaced_files"] == 1
    assert (tmp_path / "第一章.md").read_text(encoding="utf-8") == "Bob met Bob and Bob."


def test_regex_mode_and_invalid_regex_rejected(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "第1章 第12章 第3节",
    })
    report = service.replace_all(find=r"第(\d+)章", replace=r"卷\1", dry_run=False, use_regex=True)
    assert report["total_hits"] == 2
    assert (tmp_path / "第一章.md").read_text(encoding="utf-8") == "卷1 卷12 第3节"

    with pytest.raises(ValueError):
        service.replace_all(find=r"([unclosed", replace="x", dry_run=True, use_regex=True)


def test_literal_replace_does_not_interpret_regex_backslashes(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "alpha and alpha",
    })
    service.replace_all(find="alpha", replace=r"\1", dry_run=False, use_regex=False)
    assert (tmp_path / "第一章.md").read_text(encoding="utf-8") == r"\1 and \1"


def test_include_paths_limits_replacement_to_checked_files(tmp_path):
    service = make_service(tmp_path, {
        "第一章.md": "林九在船上。",
        "第二章.md": "林九走了。",
        "第三章.md": "林九回来了。",
    })
    report = service.replace_all(
        find="林九",
        replace="陈默",
        dry_run=False,
        include_paths=["第一章.md", "第三章.md"],
    )
    assert report["replaced_files"] == 2
    assert "陈默" in (tmp_path / "第一章.md").read_text(encoding="utf-8")
    assert "林九" in (tmp_path / "第二章.md").read_text(encoding="utf-8")
    assert "陈默" in (tmp_path / "第三章.md").read_text(encoding="utf-8")


def test_replace_endpoint_forwards_advanced_options(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main
    from backend.http.routers.documents import _document_service

    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    created = client.post("/api/story/projects", json={"project_id": "rep-proj", "name": "替换测试"})
    assert created.status_code in (200, 201), created.text
    from pathlib import Path
    notes_root = Path(main.get_project_notes_dir("rep-proj", create=True))
    (notes_root / "a.md").write_text("Hero and hero", encoding="utf-8")
    (notes_root / "b.md").write_text("Hero only", encoding="utf-8")
    service = _document_service("rep-proj")
    service.resolve_path("a.md")
    service.resolve_path("b.md")

    res = client.post(
        "/api/documents/replace?project_id=rep-proj",
        json={
            "find": "hero",
            "replace": "Sage",
            "dry_run": False,
            "case_sensitive": True,
            "use_regex": False,
            "include_paths": ["a.md"],
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["replaced_files"] == 1
    assert (notes_root / "a.md").read_text(encoding="utf-8") == "Hero and Sage"
    assert (notes_root / "b.md").read_text(encoding="utf-8") == "Hero only"
