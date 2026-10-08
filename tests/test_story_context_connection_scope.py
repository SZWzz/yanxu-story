import asyncio
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from backend import story_state
from backend.agent_store import AgentStore
from backend.agent_service import AgentService
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_rag import ensure_rag_index
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core_script import core_script  # noqa: E402


def test_agent_context_bundle_uses_the_three_project_databases(tmp_path, monkeypatch):
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    store = StoryStateStore(tmp_path, project_id="default")
    AgentStore(store)
    RagIndexRepository(store).ensure_schema()
    opened = []
    original_connect = story_state.sqlite3.connect

    def counted_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        opened.append(Path(connection.execute("PRAGMA database_list").fetchone()[2]).resolve())
        return connection

    monkeypatch.setattr(story_state.sqlite3, "connect", counted_connect)

    bundle = AgentService._context_bundle_for(
        "default",
        notes_root,
        store,
        {"id": "session-1"},
        {"scene": "chapter_generation", "query": "灯塔线索", "scope": "author"},
        context_window=4096,
        max_output_tokens=512,
    )

    assert bundle["project_id"] == "default"
    assert set(opened) == {
        store.db_path.resolve(),
        store.agent_db_path.resolve(),
        store.knowledge_db_path.resolve(),
    }


def test_connection_scope_reuses_connection_and_preserves_helper_commits(tmp_path):
    store = StoryStateStore(tmp_path)

    with store.connection_scope():
        first = store._connect()
        first_connection = first.execute("SELECT 1").connection
        with first:
            first.execute("CREATE TABLE connection_scope_probe (value TEXT NOT NULL)")
            first.execute("INSERT INTO connection_scope_probe (value) VALUES ('committed')")

        second = store._connect()
        assert second.execute("SELECT 1").connection is first_connection
        with second:
            row = second.execute("SELECT value FROM connection_scope_probe").fetchone()

        assert row["value"] == "committed"

    with pytest.raises(sqlite3.ProgrammingError):
        first_connection.execute("SELECT 1")


def test_connection_scope_keeps_rag_index_refreshes_persisted(tmp_path):
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    note_path = notes_root / "clue.md"
    note_path.write_text("旧线索：蓝色灯塔", encoding="utf-8")
    store = StoryStateStore(tmp_path)

    with store.connection_scope():
        first = ensure_rag_index(notes_root, store)
        note_path.write_text("新线索：红色钟楼", encoding="utf-8")
        second = ensure_rag_index(notes_root, store)

    assert first["updated_chunks"] == 1
    assert second["updated_chunks"] == 1
    with RagIndexRepository(store).store._connect() as connection:
        row = connection.execute(
            "SELECT text FROM story_rag_index_vectors WHERE project_id = ? AND path = ?",
            (store.project_id, "clue.md"),
        ).fetchone()
    assert row["text"] == "新线索：红色钟楼"


def test_connection_scope_keeps_explicit_transactions_atomic(tmp_path):
    store = StoryStateStore(tmp_path)
    with store._connect() as connection:
        connection.execute("CREATE TABLE transaction_scope_probe (value TEXT NOT NULL)")

    with store.connection_scope():
        with pytest.raises(RuntimeError, match="abort transaction"):
            with store.transaction():
                with store._connect() as connection:
                    connection.execute(
                        "INSERT INTO transaction_scope_probe (value) VALUES ('rolled back')"
                    )
                raise RuntimeError("abort transaction")

        with store._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM transaction_scope_probe").fetchone()
        assert row["count"] == 0


def test_agent_worker_context_preparation_closes_each_connection_scope(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes_root,
        stream_fn_factory=lambda **_kwargs: core_script(output_text="完成。"),
    )
    session = service.create_session("alpha")
    scope_connections = []
    original_scope = store.connection_scope

    @contextmanager
    def record_scope():
        with original_scope() as connection:
            scope_connections.append(connection)
            yield connection

    monkeypatch.setattr(store, "connection_scope", record_scope)

    async def exercise():
        await service.submit_message(
            "alpha",
            session["id"],
            request_id="connection-scope-worker",
            content="继续故事",
            context={"scope": "author"},
        )
        tasks = tuple(service._tasks.values())
        assert tasks, "submission should schedule a worker task"
        await asyncio.gather(*tasks)

    asyncio.run(exercise())

    assert len(scope_connections) >= 3
    for connection in scope_connections:
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
