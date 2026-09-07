"""V1 存储基线：先定义项目生命周期和事务边界。"""

import sqlite3
from pathlib import Path

import pytest

from storyos.storage.db import ProjectSession, open_project


def test_open_project_creates_schema_and_enables_integrity(tmp_path: Path):
    session = open_project(tmp_path / "book")

    assert isinstance(session, ProjectSession)
    assert session.project_id
    assert session.workspace_revision == 0
    connection = session.connect()
    try:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute(
            "SELECT schema_version FROM project_meta WHERE project_id = ?",
            (session.project_id,),
            ).fetchone()[0] == 4
    finally:
        connection.close()


def test_project_session_uses_explicit_project_identity(tmp_path: Path):
    first = open_project(tmp_path / "first")
    second = open_project(tmp_path / "second")

    assert first.project_id != second.project_id
    assert first.database_path != second.database_path


def test_transaction_rolls_back_domain_changes_on_failure(tmp_path: Path):
    session = open_project(tmp_path / "book")

    with pytest.raises(RuntimeError):
        with session.transaction() as connection:
            connection.execute(
                "INSERT INTO chapters (id, project_id, display_order, title) VALUES (?, ?, ?, ?)",
                ("chapter-1", session.project_id, 1, "第一章"),
            )
            raise RuntimeError("injected failure")

    connection = session.connect()
    try:
        assert connection.execute("SELECT COUNT(*) FROM chapters").fetchone()[0] == 0
    finally:
        connection.close()
