"""蓝图四表 schema：由 store 初始化、幂等、旧库可升级（B03）。"""

from __future__ import annotations

from backend.story_blueprint_schema import BLUEPRINT_TABLES
from backend.story_schema import initialize_extension_schema
from backend.story_state import StoryStateStore


def _objects(tmp_path, project_id: str = "alpha") -> tuple[set[str], set[str]]:
    store = StoryStateStore(tmp_path, project_id=project_id)
    with store._connect() as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        indexes = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")
        }
    return tables, indexes


def test_store_initialization_owns_the_four_blueprint_tables(tmp_path):
    tables, indexes = _objects(tmp_path)

    assert set(BLUEPRINT_TABLES) <= tables
    assert {
        "idx_blueprint_heads_scope",
        "idx_blueprint_revisions_scope",
        "idx_blueprint_drafts_scope",
        "idx_blueprint_operations_kind",
    } <= indexes


def test_initialization_runs_twice_without_adding_objects_or_rows(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        before = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        initialize_extension_schema(connection)
        initialize_extension_schema(connection)
        after = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in BLUEPRINT_TABLES
        }

    assert after == before
    # 初始化不创建空的采用版本，也不写任何行。
    assert counts == {table: 0 for table in BLUEPRINT_TABLES}
    assert store.blueprint_service().current("book")["alignment"] == "empty"


def test_an_older_database_gains_the_tables_without_losing_its_chapters(tmp_path):
    """旧库（蓝图之前建的）升上来：旧章身份不变，且不会凭空多出采用版本。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(note_path="章节/旧章.md", title="旧章")

    # 模拟"蓝图之前"的库：删掉四表后再让初始化重建。
    with store._connect() as connection:
        for table in ("story_blueprint_drafts", "story_blueprint_revisions",
                      "story_blueprint_heads", "story_blueprint_operations"):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        initialize_extension_schema(connection)
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        revisions = connection.execute(
            "SELECT COUNT(*) FROM story_blueprint_revisions"
        ).fetchone()[0]

    assert set(BLUEPRINT_TABLES) <= tables
    assert revisions == 0
    reopened = StoryStateStore(tmp_path, project_id="alpha")
    assert reopened.get_chapter(chapter["id"])["title"] == "旧章"
    assert reopened.get_chapter(chapter["id"])["note_path"] == "章节/旧章.md"
