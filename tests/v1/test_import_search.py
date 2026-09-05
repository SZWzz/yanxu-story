from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.context.search import search
from storyos_v1.manuscript.anchors import SourceRef, resolve_source
from storyos_v1.projects.text_import import preview_text
from storyos_v1.storage.db import open_project


def test_text_preview_preserves_unicode_and_normalizes_newlines():
    preview = preview_text("第1章 雨夜\r\n林昭看见🌧️。\r\n第2章 门\n门开了。".encode("utf-8"))
    assert preview.encoding == "utf-8"
    assert [chunk.title for chunk in preview.chunks] == ["第1章 雨夜", "第2章 门"]
    assert preview.chunks[0].body == "林昭看见🌧️。"


def test_source_anchor_is_exact_then_stale(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "证据", "body": "甲乙丙"}).json["chapter"]
    source = SourceRef(chapter["id"], chapter["current_revision_id"], 1, 2, quote="乙")
    assert resolve_source(session, source).status == "exact"
    api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "body": "甲X丙"})
    assert resolve_source(session, source).status == "exact"  # old revision remains immutable
    stale = SourceRef(chapter["id"], "revision-missing", 0, 1, quote="甲")
    assert resolve_source(session, stale).status == "missing"


def test_search_pov_scope_hides_future_chapters(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first = api_request(session, "POST", "/api/v1/chapters", {"title": "一", "pov": "林", "body": "秘密在这里"}).json["chapter"]
    api_request(session, "POST", "/api/v1/chapters", {"title": "二", "pov": "林", "body": "秘密以后揭晓"})
    api_request(session, "POST", "/api/v1/chapters", {"title": "三", "pov": "周", "body": "秘密旁观"})
    author = search(session, "秘密", scope="author")
    assert len(author) == 3
    pov = search(session, "秘密", scope="pov", chapter_id=first["id"])
    assert [hit["chapter_id"] for hit in pov] == [first["id"]]


def test_import_preview_and_search_api(tmp_path: Path):
    session = open_project(tmp_path / "book")
    preview = api_request(session, "POST", "/api/v1/imports/preview", {"content": "# 第一章\n回声"})
    assert preview.status == 200 and preview.json["preview"]["chunks"][0]["body"] == "回声"
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "一", "body": "回声"}).json["chapter"]
    result = api_request(session, "GET", f"/api/v1/search?q=%E5%9B%9E%E5%A3%B0&chapter_id={chapter['id']}")
    assert result.status == 200 and result.json["hits"][0]["start"] == 0
