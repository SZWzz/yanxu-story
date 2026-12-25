"""字数统计与目标（2026-11-24 创作者缺失功能 2）。

审计发现：前端 `domain/markdown.ts#textStats` 只算**当前打开的单篇**文档。
长篇作者需要「本章 / 全书 / 目标」三个数。

**口径必须与前端一致**，否则同一个文档在编辑器里显示 46 字、在统计里显示 52 字 ——
作者会以为工具在骗他。前端口径（`markdown.ts:47`）：

    WORD = /[\\p{Script=Han}]|[\\p{L}\\p{N}_]+/gu

汉字逐字计，其他字母/数字/下划线串算一个词；`characters` 数非空白码点。
"""

from __future__ import annotations

import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore
from backend.word_count import count_text, project_word_count


def make_project(tmp_path, chapters):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    for title, content in chapters:
        adapter.create(note_path=f"{title}.md", title=title, content=content, status="completed")
    return store


def test_han_characters_count_one_each():
    assert count_text("雾从河面升起")["words"] == 6


def test_latin_runs_count_once():
    assert count_text("hello world")["words"] == 2


def test_mixed_text_matches_the_frontend_rule():
    """与 `frontend/src/domain/markdown.ts#textStats` 同一份规则。"""
    stats = count_text("雾从河面升起 hello world 2026")
    assert stats["words"] == 6 + 2 + 1
    # characters 数非空白码点
    assert stats["characters"] == len("雾从河面升起helloworld2026")


def test_whitespace_is_not_a_character():
    assert count_text("  a  b  ")["characters"] == 2


def test_empty_text_is_zero():
    assert count_text("") == {"words": 0, "characters": 0}


def test_project_word_count_lists_every_chapter(tmp_path):
    store = make_project(tmp_path, [("第一章", "雾从河面升起。"), ("第二章", "天亮之前，雾散了。")])
    result = project_word_count(store, notes_root=tmp_path)

    assert [row["title"] for row in result["chapters"]] == ["第一章", "第二章"]
    assert result["total"]["words"] == sum(row["words"] for row in result["chapters"])
    assert result["total"]["characters"] == sum(row["characters"] for row in result["chapters"])


def test_project_word_count_has_no_target_by_default(tmp_path):
    store = make_project(tmp_path, [("第一章", "雾从河面升起。")])
    assert project_word_count(store, notes_root=tmp_path)["target"] is None


def test_a_target_can_be_set_and_read_back(tmp_path):
    store = make_project(tmp_path, [("第一章", "雾从河面升起。")])
    store.set_word_count_target(words=100_000, characters=None)

    result = project_word_count(store, notes_root=tmp_path)
    assert result["target"] == {"words": 100_000, "characters": None}


def test_the_target_can_be_cleared(tmp_path):
    store = make_project(tmp_path, [("第一章", "雾从河面升起。")])
    store.set_word_count_target(words=100_000, characters=None)
    store.set_word_count_target(words=None, characters=None)
    assert project_word_count(store, notes_root=tmp_path)["target"] is None


def test_a_negative_target_is_refused(tmp_path):
    store = make_project(tmp_path, [("第一章", "雾从河面升起。")])
    with pytest.raises(ValueError):
        store.set_word_count_target(words=-1, characters=None)


def test_word_count_reads_a_non_default_projects_notes(tmp_path, monkeypatch):
    """非默认项目的笔记在 .storyide/projects/<id>/notes 下，字数不能读成 0。"""
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post("/api/story/projects", json={"project_id": "alpha", "name": "字数验证"})
    assert created.status_code == 200, created.text
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={
            "title": "第一章",
            "note_path": "章节/第一章.md",
            "content": "雾从河面升起。",
            "status": "completed",
        },
    )
    assert chapter.status_code == 200, chapter.text

    result = client.get("/api/story/word-count?project_id=alpha")
    assert result.status_code == 200, result.text
    payload = result.json()
    assert payload["chapters"][0]["words"] == 6
    assert payload["total"]["words"] == 6
