from __future__ import annotations

import sqlite3
from pathlib import Path

from backend.agent_store import AgentStore
from backend.project_context import ProjectContext


def test_agent_store_uses_vault_agent_database_and_keeps_projects_isolated(tmp_path):
    alpha = ProjectContext(tmp_path, "alpha")
    beta = ProjectContext(tmp_path, "beta")
    alpha_agents = AgentStore(alpha.story_store)
    created = alpha_agents.create_session(title="alpha only")
    beta_agents = AgentStore(beta.story_store)

    with alpha_agents._connect() as connection:
        database_path = Path(
            next(row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "main")
        )
    with beta_agents._connect() as connection:
        beta_database_path = Path(
            next(row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "main")
        )

    assert database_path == alpha.agent_db_path
    assert beta_database_path == beta.agent_db_path == database_path
    assert beta_agents.get_session(created["id"]) is None


def test_legacy_story_agent_tables_migrate_once_and_remain_read_only(tmp_path):
    context = ProjectContext(tmp_path, "alpha")
    original_agents = AgentStore(context.story_store)
    original_session = original_agents.create_session(title="legacy session")
    original_agents.create_turn(
        original_session["id"], request_id="legacy-turn", prompt="原有历史"
    )

    source = sqlite3.connect(context.agent_db_path)
    target = sqlite3.connect(context.story_db_path)
    try:
        target.execute("PRAGMA foreign_keys = OFF")
        target.execute("ATTACH DATABASE ? AS legacy_agent", (str(context.agent_db_path),))
        tables = [
            str(row[0])
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
            if str(row[0]).startswith(("agent_", "agent_v2_"))
            and str(row[0]) != "agent_db_migrations"
            and str(row[0]) != "agent_v2_history_search_fts"
            and not str(row[0]).startswith("agent_v2_history_search_fts_")
        ]
        for table in tables:
            ddl = source.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()[0]
            target.execute(ddl)
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            target.execute(
                f"INSERT INTO main.{quoted} SELECT * FROM legacy_agent.{quoted}"
            )
        for row in source.execute(
            "SELECT sql FROM sqlite_master WHERE type IN ('index', 'trigger') "
            "AND sql IS NOT NULL ORDER BY type, name"
        ):
            target.execute(str(row[0]))
        target.commit()
    finally:
        source.close()
        target.close()

    connection = sqlite3.connect(context.agent_db_path)
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    context.agent_db_path.unlink()
    Path(f"{context.agent_db_path}-wal").unlink(missing_ok=True)
    Path(f"{context.agent_db_path}-shm").unlink(missing_ok=True)

    migrated_store = ProjectContext(tmp_path, "alpha").story_store
    migrated_agents = AgentStore(migrated_store)
    assert migrated_agents.get_session(original_session["id"])["title"] == "legacy session"
    assert len(migrated_agents.list_turns(original_session["id"])) == 1
    with sqlite3.connect(migrated_store.agent_db_path) as connection:
        marker = connection.execute(
            "SELECT status, row_summary_json FROM agent_db_migrations "
            "WHERE migration_key = 'legacy-agent-tables-v1'"
        ).fetchone()
        assert marker is not None and marker[0] == "complete"
        assert '"agent_v2_sessions"' in marker[1]
    with sqlite3.connect(migrated_store.db_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_sessions WHERE project_id = 'alpha'"
        ).fetchone()[0] == 1

    migrated_agents.create_session(title="new write")
    reopened = AgentStore(ProjectContext(tmp_path, "alpha").story_store)
    assert len(reopened.list_sessions(archive="all")["sessions"]) == 2
    with sqlite3.connect(migrated_store.db_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_sessions WHERE project_id = 'alpha'"
        ).fetchone()[0] == 1
    with sqlite3.connect(migrated_store.db_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_sessions WHERE project_id = 'alpha'"
        ).fetchone()[0] == 1
