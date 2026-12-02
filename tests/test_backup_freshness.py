"""备份不能 20 天没人管（2026-11-28 审计 A2）。

审计量到：

```
data/.storyide/backups/
  pre-context-tool-fix-20261108-195014-agent.sqlite3   343 MB   11-08 19:50
  pre-context-tool-fix-20261108-195014-story.sqlite3   166 MB   11-08 19:50

当前：
  agent.sqlite3    439 MB   11-28 17:52
  story.sqlite3    200 MB   11-28 19:18
```

**20 天没备份**，story 库从 166MB 涨到 200MB。`create_story_backup` 只有手动触发，
没有定时任务、没有启动检查 —— 作者不点就永远不备份。

这一文件守的是「备份年龄要能被看见、能被自动补上」这一层。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.story_state import StoryStateStore


def _project(tmp_path: Path) -> StoryStateStore:
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="alpha", name="备份探针")
    return StoryStateStore(tmp_path, project_id="alpha")


def test_backup_age_is_reported(tmp_path):
    """必须能问出「上次备份是多久以前」。"""

    from backend.story_backup import backup_age_seconds, backup_directory

    store = _project(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()

    # 没有备份时：返回 None（不是 0，也不是负数）
    assert backup_age_seconds(store, notes) is None

    from backend.story_backup import create_story_backup

    destination = backup_directory(store, notes) / "probe.zip"
    create_story_backup(store, notes, destination)

    age = backup_age_seconds(store, notes)
    assert age is not None
    assert 0 <= age < 60, f"刚备份完，年龄应该是几秒，实测 {age}"


def test_a_stale_backup_is_flagged(tmp_path):
    """超过阈值必须能被判成「该备份了」。"""

    from backend.story_backup import backup_is_stale, backup_directory

    store = _project(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()

    # 没有备份 = 该备份
    assert backup_is_stale(store, notes, max_age_seconds=24 * 3600) is True

    from backend.story_backup import create_story_backup

    create_story_backup(store, notes, backup_directory(store, notes) / "probe.zip")
    assert backup_is_stale(store, notes, max_age_seconds=24 * 3600) is False

    # 把备份文件的 mtime 推到 30 天前
    old = time.time() - 30 * 24 * 3600
    for path in backup_directory(store, notes).glob("*.zip"):
        import os

        os.utime(path, (old, old))
    assert backup_is_stale(store, notes, max_age_seconds=24 * 3600) is True


def test_the_health_payload_reports_backup_age():
    """`/health` 必须报备份年龄 —— 否则作者永远不知道它过期了。"""

    import re

    source = (
        Path(__file__).resolve().parents[1] / "backend" / "http" / "routers" / "system.py"
    ).read_text(encoding="utf-8")
    assert "backup" in source.lower(), "`/health` 不报备份状态"
    assert re.search(r"backup_age|backup_stale|last_backup", source), (
        "`/health` 没有备份年龄/过期字段"
    )


def test_a_stale_backup_is_taken_automatically_on_startup(tmp_path):
    """启动时如果备份过期，必须**自动补一次** —— 不能只提示不动手。

    2026-11-28 审计 A2：备份停在 20 天前也没人知道。上一轮加了「能看见年龄」，
    这一条加「自动补上」。
    """

    from backend.story_backup import (
        backup_age_seconds,
        backup_directory,
        ensure_fresh_backup,
    )

    store = _project(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()

    # 没有备份 → 启动时应该补一次
    assert backup_age_seconds(store, notes) is None
    created = ensure_fresh_backup(store, notes, max_age_seconds=24 * 3600)
    assert created is True, "启动时没有自动备份"
    age = backup_age_seconds(store, notes)
    assert age is not None and age < 60

    # 刚备份过 → 不该再备份
    assert ensure_fresh_backup(store, notes, max_age_seconds=24 * 3600) is False


def test_the_startup_hook_is_wired_into_the_app():
    """启动钩子必须真的被调用 —— 写了函数没人调等于没做。"""

    import re

    source = (
        Path(__file__).resolve().parents[1] / "backend" / "main.py"
    ).read_text(encoding="utf-8")
    assert re.search(r"ensure_fresh_backup|_ensure_startup_backup", source), (
        "`main.py` 没有调用自动备份 —— 启动时不会补"
    )
