"""字数统计与目标（2026-11-24 创作者缺失功能 2）。

前端 `domain/markdown.ts#textStats` 只算当前打开的单篇文档。长篇作者需要
「本章 / 全书 / 目标」三个数。

**口径必须与前端一致**：同一个文档在编辑器里显示 46 字、在统计里显示 52 字，
作者会以为工具在骗他。规则抄自 `frontend/src/domain/markdown.ts:47`：

    WORD = /[\\p{Script=Han}]|[\\p{L}\\p{N}_]+/gu

汉字逐字计，其他字母/数字/下划线串算一个词；`characters` 数非空白码点。
"""

from __future__ import annotations

import unicodedata
from typing import Any

#: 与前端 `markdown.ts#WORD` 逐字对应：`/[\p{Script=Han}]|[\p{L}\p{N}_]+/gu`。
#:
#: 标准库 `re` 不支持 `\p{...}`，而 `regex` 库不在 `requirements.txt` 里 ——
#: 所以这里手写扫描，不引入新依赖（AGENTS.md「优先标准库」）。
_HAN_RANGES = (
    (0x3400, 0x4DBF),   # CJK 扩展 A
    (0x4E00, 0x9FFF),   # CJK 基本区
    (0xF900, 0xFAFF),   # 兼容汉字
    (0x20000, 0x2FA1F), # 扩展 B–F
)


def _is_han(point: str) -> bool:
    code = ord(point)
    return any(low <= code <= high for low, high in _HAN_RANGES)


def _is_word_char(point: str) -> bool:
    r"""`\p{L}` / `\p{N}` / `_` —— 字母、数字、下划线。"""
    if point == "_":
        return True
    category = unicodedata.category(point)
    return category.startswith("L") or category.startswith("N")


def count_text(text: str) -> dict[str, int]:
    """按前端口径数一份文本。"""
    source = text or ""
    characters = 0
    words = 0
    in_run = False
    for point in source:
        if not point.isspace():
            characters += 1
        if _is_han(point):
            # 汉字逐字计，并打断正在进行的字母/数字串。
            words += 1
            in_run = False
            continue
        if _is_word_char(point):
            if not in_run:
                words += 1
                in_run = True
            continue
        in_run = False
    return {"words": words, "characters": characters}


def project_word_count(store: Any, *, notes_root: Any) -> dict[str, Any]:
    """全书字数：逐章 + 合计 + 目标。

    章节顺序与交付一致（`_ordered_delivery_chapters` 的口径），这样作者在交付面板
    与统计面板看到的是同一个顺序。
    """
    from .story_narrative import NarrativeStore

    narrative = NarrativeStore(store, notes_root=notes_root)
    chapters: list[dict[str, Any]] = []
    total_words = 0
    total_characters = 0
    for chapter in narrative._ordered_delivery_chapters():
        content = narrative._chapter_content(chapter) or ""
        stats = count_text(content)
        chapters.append(
            {
                "chapter_id": str(chapter["id"]),
                "title": str(chapter.get("title") or ""),
                "words": stats["words"],
                "characters": stats["characters"],
            }
        )
        total_words += stats["words"]
        total_characters += stats["characters"]
    return {
        "chapters": chapters,
        "total": {"words": total_words, "characters": total_characters},
        "target": store.get_word_count_target(),
    }


def _ensure_target_table(store: Any) -> None:
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_word_count_target (
                project_id TEXT PRIMARY KEY,
                words INTEGER,
                characters INTEGER,
                updated_at TEXT NOT NULL
            )
            """
        )


def get_word_count_target(store: Any) -> dict[str, int | None] | None:
    """读全书目标；没设过返回 `None`（不是 `{words: 0}` —— 那会被读成「目标为零」）。"""
    _ensure_target_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT words, characters FROM story_word_count_target WHERE project_id = ?",
            (store.project_id,),
        ).fetchone()
    if row is None:
        return None
    words = row["words"]
    characters = row["characters"]
    if words is None and characters is None:
        return None
    return {"words": words, "characters": characters}


def set_word_count_target(store: Any, *, words: int | None, characters: int | None) -> None:
    """设/清全书目标。两个都传 `None` 就是清空。"""
    for label, value in (("words", words), ("characters", characters)):
        if value is not None and (not isinstance(value, int) or value < 0):
            raise ValueError(f"{label} target must be a non-negative integer or None")
    _ensure_target_table(store)
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with store._connect() as connection:
        if words is None and characters is None:
            connection.execute(
                "DELETE FROM story_word_count_target WHERE project_id = ?",
                (store.project_id,),
            )
            return
        connection.execute(
            """
            INSERT INTO story_word_count_target (project_id, words, characters, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
                words = excluded.words,
                characters = excluded.characters,
                updated_at = excluded.updated_at
            """,
            (store.project_id, words, characters, now),
        )


def _ensure_chapter_target_table(store: Any) -> None:
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_chapter_word_targets (
                project_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                words INTEGER,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (project_id, chapter_id)
            )
            """
        )


def get_chapter_word_target(store: Any, chapter_id: str) -> dict[str, int | None] | None:
    """读某一章的字数目标；没设过返回 None。"""

    _ensure_chapter_target_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT words FROM story_chapter_word_targets WHERE project_id = ? AND chapter_id = ?",
            (store.project_id, chapter_id),
        ).fetchone()
    if row is None or row["words"] is None:
        return None
    return {"words": int(row["words"])}


def set_chapter_word_target(store: Any, chapter_id: str, *, words: int | None) -> dict[str, int | None] | None:
    """设/清某一章的字数目标。传 None 就是清空。"""

    if words is not None and (not isinstance(words, int) or isinstance(words, bool) or words < 0):
        raise ValueError("words target must be a non-negative integer or None")
    _ensure_chapter_target_table(store)
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with store._connect() as connection:
        if words is None:
            connection.execute(
                "DELETE FROM story_chapter_word_targets WHERE project_id = ? AND chapter_id = ?",
                (store.project_id, chapter_id),
            )
            return None
        connection.execute(
            """
            INSERT INTO story_chapter_word_targets (project_id, chapter_id, words, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(project_id, chapter_id) DO UPDATE SET
                words = excluded.words,
                updated_at = excluded.updated_at
            """,
            (store.project_id, chapter_id, words, now),
        )
    return {"words": words}
