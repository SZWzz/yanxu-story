"""Plot drafts are durable, project-owned and never restored as executable requests."""

from backend.story_backup import counted_table_names
from backend.story_state import StoryStateStore

TABLES = {
    "story_plot_batches",
    "story_plot_batch_operations",
    "story_plot_graphs",
    "story_plot_revisions",
    "story_plot_workflows",
    "story_plot_changes",
    "story_plot_confirmations",
    "story_plot_operations",
}


def test_plot_tables_added_to_v13_without_touching_chapter_and_covered_by_backup(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(note_path="12.md", title="雨夜渡口")
    with store._connect() as connection:
        for table in sorted(TABLES, key=lambda name: name.endswith("graphs")):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("UPDATE schema_meta SET value='13' WHERE key='schema_version'")
    for _ in range(2):
        store = StoryStateStore(tmp_path, project_id="alpha")
        with store._connect() as connection:
            assert all(store._table_exists(connection, t) for t in TABLES)
        assert store.get_chapter(chapter["id"]) == chapter
        assert store.schema_info()["schema_version"] >= 14
    assert TABLES <= set(counted_table_names())
