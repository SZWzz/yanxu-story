"""章节修订必须存正文快照，不能只存 hash（2026-11-28 审计事故）。

审计时我误用 `PATCH /api/story/chapters/{id}` 覆盖了作者的真实第一章，
把它变成 9 个字符。**正文永久丢失** —— 因为：

```
chapter_revisions: ['id', 'chapter_id', 'project_id', 'base_revision_id',
                    'content_hash', 'content_length', 'author', 'created_at']
```

只有 hash 和长度，正文只在磁盘文件里。所有备份（`/tmp` 的、`backups/` 的）
也都只有 hash。最后是从 `agent.sqlite3` 的 `agent_v2_operations.result_json`
里找到 Agent 恰好读过的那一份才救回来 —— **那是运气，不是设计**。

后果：

- 任何一次误写都会永久丢失正文；
- 界面上「历史版本」可查，但**内容不可恢复**；
- 备份救不了正文。

这一文件守的是「历史版本要真的能回去」这一层。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from backend.story_documents import ChapterDocumentAdapter, content_fingerprint
from backend.story_state import StoryStateStore


def _project(tmp_path: Path) -> tuple[StoryStateStore, Path]:
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="alpha", name="修订快照")
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    return StoryStateStore(tmp_path, project_id="alpha"), notes


def test_a_revision_stores_the_content_it_describes(tmp_path):
    """每次修订必须存下当时的正文 —— 否则「历史版本」只是个 hash。"""

    store, notes = _project(tmp_path)
    adapter = ChapterDocumentAdapter(notes, store)
    content = "# 第一章\n\n她推门进来。\n"
    chapter = adapter.create(note_path="第一章.md", title="第一章", content=content, status="completed")

    with store._connect() as connection:
        row = connection.execute(
            "SELECT content FROM chapter_revisions WHERE id = ?",
            (chapter["current_revision_id"],),
        ).fetchone()
    assert row is not None
    assert row["content"] == content, "修订没有存正文"


def test_the_stored_content_matches_the_hash(tmp_path):
    """存的正文必须与 `content_hash` 对得上 —— 否则恢复出来是错的。"""

    store, notes = _project(tmp_path)
    adapter = ChapterDocumentAdapter(notes, store)
    content = "# 第一章\n\n她推门进来。\n"
    chapter = adapter.create(note_path="第一章.md", title="第一章", content=content, status="completed")

    with store._connect() as connection:
        row = connection.execute(
            "SELECT content, content_hash, content_length FROM chapter_revisions WHERE id = ?",
            (chapter["current_revision_id"],),
        ).fetchone()
    assert content_fingerprint(row["content"]) == row["content_hash"]
    assert len(row["content"]) == row["content_length"]


def test_an_overwritten_chapter_can_be_restored_from_its_revision(tmp_path):
    """覆盖之后必须能从修订里把正文拿回来 —— 这是这条判据的全部意义。"""

    store, notes = _project(tmp_path)
    adapter = ChapterDocumentAdapter(notes, store)
    original = "# 第一章\n\n她推门进来。\n"
    chapter = adapter.create(note_path="第一章.md", title="第一章", content=original, status="completed")
    first_revision = chapter["current_revision_id"]

    # 模拟误写：直接覆盖磁盘
    (notes / "第一章.md").write_text("# 覆盖\n", encoding="utf-8")

    with store._connect() as connection:
        row = connection.execute(
            "SELECT content FROM chapter_revisions WHERE id = ?", (first_revision,)
        ).fetchone()
    assert row["content"] == original, "覆盖后拿不回原文 —— 修订没存正文"


def test_the_schema_version_was_bumped(tmp_path):
    """加列是 schema 变更，版本号必须跟着走 —— 否则老库不会迁移。"""

    from backend.schema_versions import STORY_SCHEMA_VERSION

    store, _notes = _project(tmp_path)
    info = store.schema_info()
    assert info["schema_version"] == STORY_SCHEMA_VERSION
    assert STORY_SCHEMA_VERSION >= 12, "加 `content` 列应该把版本推到 12"
