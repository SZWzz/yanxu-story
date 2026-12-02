"""不存在的项目不许读、更不许写（P0-4，2026-11-24 第二轮审计）。

审计发现：`GET /api/story/word-count?project_id=probe-ghost` 返回 **200**，
`PUT /api/story/word-count/target` 也返回 200 —— 而且那个值**真的被存下来了**，
`GET` 能读回 777。真实 vault 的 `story_word_count_target` 表因此多了一行
`probe-none`（已清掉）。

根因不在这些 handler，在 `ProjectContextRegistry.get`：它对任何**形状合法**的 id
都无条件造一个 context，从不检查项目是否存在。而 `story_store_for_runtime` 会检查
（`get_project(create_if_missing=False)`）。同一个概念有两套语义，谁用哪套是随机的。

这一文件守的是「项目边界」这一层：不存在的项目必须报错，且**不能留下任何行**。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from backend.story_state import StoryStateError, StoryStateStore

GHOST = "probe-ghost-project"


def _store(tmp_path: Path) -> StoryStateStore:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="边界门禁")
    return StoryStateStore(tmp_path, project_id="alpha")


def _rows_for(tmp_path: Path, table: str, project_id: str) -> int:
    database = tmp_path / ".storyide" / "story.sqlite3"
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None:
            return 0
        return int(
            connection.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id = ?", (project_id,)).fetchone()[0]
        )
    finally:
        connection.close()


def test_a_ghost_project_cannot_read_the_word_count(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    ghost = client.get(f"/api/story/word-count?project_id={GHOST}")
    assert ghost.status_code >= 400, f"不存在的项目读到了字数：{ghost.text}"
    assert "project not found" in ghost.text, ghost.text


def test_a_ghost_project_cannot_write_a_word_count_target(tmp_path, monkeypatch):
    """写比读更严重：它会**留下行**。"""

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    wrote = client.put(f"/api/story/word-count/target?project_id={GHOST}", json={"words": 777})
    assert wrote.status_code >= 400, f"不存在的项目写进了目标：{wrote.text}"
    assert _rows_for(tmp_path, "story_word_count_target", GHOST) == 0, "幽灵项目在库里留下了行"


def test_a_ghost_project_cannot_read_the_timeline(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    ghost = client.get(f"/api/story/timeline?project_id={GHOST}")
    assert ghost.status_code >= 400, ghost.text
    assert "project not found" in ghost.text, ghost.text


def test_a_ghost_project_cannot_read_a_blueprint(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    ghost = client.get(f"/api/story/blueprints/current?scope_key=book&project_id={GHOST}")
    assert ghost.status_code >= 400, ghost.text
    assert "project not found" in ghost.text, ghost.text


def test_a_real_project_still_reads_all_three(tmp_path, monkeypatch):
    """反方向看守：修成"什么都读不到"比不修更糟。"""

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post("/api/story/projects", json={"project_id": "alpha", "name": "边界门禁"})
    assert created.status_code == 200, created.text

    assert client.get("/api/story/word-count?project_id=alpha").status_code == 200
    assert client.get("/api/story/timeline?project_id=alpha").status_code == 200
    assert client.get("/api/story/blueprints/current?scope_key=book&project_id=alpha").status_code == 200
    assert client.put("/api/story/word-count/target?project_id=alpha", json={"words": 1000}).status_code == 200
    assert _rows_for(tmp_path, "story_word_count_target", "alpha") == 1


def test_the_registry_stays_a_factory_but_reads_go_through_the_checked_entry(tmp_path):
    """检查刻意**不**放在 `ProjectContextRegistry.get` 上。

    它是建 context 的工厂：`create_project` / `claim` 必须先拿到 context 才能建项目。
    把检查放那儿会让"新建项目"永远失败。读接口一律走 `context_for_runtime`，
    检查在那里 —— 8 个 router 各自复制的 `get_project_context` 全都落到那一句上。
    """

    from backend.project_context import ProjectContextRegistry

    registry = ProjectContextRegistry()
    # 工厂仍然能造 context（否则建项目就没路了）
    assert registry.get(tmp_path, GHOST).project_id == GHOST
    # 但读接口的入口会拒绝它
    from backend.project_context import existing_context_for_runtime

    class _Runtime:
        project_id = "default"
        config = {"storage": {"notes_dir": str(tmp_path)}}
        project_contexts = registry

    with pytest.raises(StoryStateError, match="project not found"):
        existing_context_for_runtime(_Runtime(), GHOST)
