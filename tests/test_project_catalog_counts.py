"""项目目录里那两个数字：对话数（全部）与文稿数（不含回收区）。

左栏的「对话 N」「文稿 N」和项目切换器每一行的副标题都读这一处。这条判据量的是三件事：

1. 两张表都是**懒建**的：没跑过 Agent / 文稿那一块的 vault 里它们根本不存在，
   这时候要回 0，不能抛 "no such table"（首次运行的 vault 走的正是这条路）；
2. 文稿数不含回收区（`trashed_at is not null` 的那些不算）；
3. 对话数不按归档过滤 —— 目录说的是“这个项目里有多少对话”，不是“列表这一页有几条”。
"""

from __future__ import annotations

from backend.agent_store import AgentStore
from backend.project_service import _project_tallies
from backend.story_state import StoryStateStore


def test_a_fresh_vault_reports_zeroes_instead_of_missing_tables(tmp_path):
    """首次运行的 vault：两张表都还没有，这里必须回 0 而不是抛异常。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    with store._connect() as connection:
        assert _project_tallies(connection, "alpha") == {"conversations": 0, "documents": 0}


def test_counts_ignore_the_recycle_bin_and_the_archive_filter(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="beta", name="Beta")
    agent = AgentStore(store)
    beta_agent = AgentStore(StoryStateStore(tmp_path, project_id="beta"))
    sessions = [agent.create_session(title=title) for title in ("s1", "s2", "s3")]
    agent.update_session_metadata(
        sessions[1]["id"], archived=True, expected_updated_at=sessions[1]["updated_at"]
    )
    beta_agent.create_session(title="beta-session")
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE documents (
                document_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, path TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'note', needs_reassociation INTEGER NOT NULL DEFAULT 0,
                trashed_at TEXT
            )
            """
        )
        connection.executemany(
            "INSERT INTO documents (document_id, project_id, path, trashed_at) VALUES (?, 'alpha', ?, ?)",
            [("d1", "章节/01.md", None), ("d2", "章节/02.md", None), ("d3", "回收/03.md", "2026-10-01T00:00:00")],
        )
    with store._connect() as connection, store._open_agent_connection() as agent_connection:
        # 3 个对话（含已归档的 s2），2 份文稿（回收区那份不算）。
        assert _project_tallies(connection, "alpha", agent_connection) == {
            "conversations": 3, "documents": 2,
        }
        assert _project_tallies(connection, "beta", agent_connection)["conversations"] == 1


def test_counts_never_leak_across_projects(tmp_path):
    """目录是逐项目数的：另一个项目的对话与文稿不许算进这一行。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="beta", name="Beta")
    AgentStore(store).create_session(title="alpha-session")
    AgentStore(StoryStateStore(tmp_path, project_id="beta")).create_session(title="beta-session")
    with store._connect() as connection:
        connection.execute("CREATE TABLE documents (document_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, path TEXT, trashed_at TEXT)")
        connection.executemany(
            "INSERT INTO documents (document_id, project_id, path, trashed_at) VALUES (?, ?, ?, NULL)",
            [("d1", "alpha", "a.md"), ("d2", "beta", "b.md")],
        )
    with store._connect() as connection, store._open_agent_connection() as agent_connection:
        assert _project_tallies(connection, "alpha", agent_connection) == {
            "conversations": 1, "documents": 1,
        }
        assert _project_tallies(connection, "beta", agent_connection) == {
            "conversations": 1, "documents": 1,
        }
