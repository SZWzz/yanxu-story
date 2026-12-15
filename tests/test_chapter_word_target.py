"""本章字数目标：长篇作者按章控字数，全书目标不够用。"""

from __future__ import annotations

import pytest

from backend.story_state import StoryStateError, StoryStateStore


def _store(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(note_path="chapters/one.md", title="第一章", status="drafting")
    return store, chapter["id"]


def test_a_chapter_starts_without_a_target(tmp_path):
    store, chapter_id = _store(tmp_path)

    assert store.get_chapter_word_target(chapter_id) is None


def test_a_target_is_saved_per_chapter(tmp_path):
    store, chapter_id = _store(tmp_path)
    other = store.create_chapter(note_path="chapters/two.md", title="第二章", status="drafting")["id"]

    assert store.set_chapter_word_target(chapter_id, words=3000) == {"words": 3000}
    store.set_chapter_word_target(other, words=1500)

    assert store.get_chapter_word_target(chapter_id) == {"words": 3000}
    assert store.get_chapter_word_target(other) == {"words": 1500}


def test_clearing_a_target_removes_it(tmp_path):
    store, chapter_id = _store(tmp_path)
    store.set_chapter_word_target(chapter_id, words=3000)

    assert store.set_chapter_word_target(chapter_id, words=None) is None
    assert store.get_chapter_word_target(chapter_id) is None


def test_a_negative_target_is_refused(tmp_path):
    store, chapter_id = _store(tmp_path)

    with pytest.raises(ValueError):
        store.set_chapter_word_target(chapter_id, words=-1)


def test_targets_do_not_cross_projects(tmp_path):
    alpha, chapter_id = _store(tmp_path / "alpha")
    beta = StoryStateStore(tmp_path / "beta", project_id="beta")

    alpha.set_chapter_word_target(chapter_id, words=3000)

    assert beta.get_chapter_word_target(chapter_id) is None
