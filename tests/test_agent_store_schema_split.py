"""Guards for the step-4 split: AgentStore's schema/migration owner moves out.

`AgentStore` keeps the connection, the lock, and the write gate; the DDL and
migrations move to ``backend.agent_store_schema`` as plain functions over a
connection. Two things can go wrong and both are checked here:

* the database shape changes (20 agent tables + indexes + columns) -- locked
  against ``tests/agent_store_schema_shape.json``, captured before the move;
* a caller stops reaching the moved code. ``AgentStore._preflight_task_schema``
  and ``AgentStore.get_agent_schema_version`` are called from other modules
  (story_state, story_backup, upgrade) and must keep working *and* delegation is
  asserted by patching the module function and watching the class facade call it.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((REPO_ROOT / "tests" / "agent_store_schema_shape.json").read_text(encoding="utf-8"))

SCHEMA_FUNCTIONS = (
    "agent_task_tables",
    "preflight_task_schema",
    "create_event_recovery_tables",
    "create_context_compression_tables",
    "create_task_session_indexes",
    "create_task_summary_indexes",
    "create_task_decision_indexes",
    "create_task_batch_tables",
    "create_task_batch_control_table",
    "create_context_preparation_tables",
    "initialize_task_schema",
    "initialize_agent_schema",
    "agent_schema_version",
)


def _module():
    import importlib

    return importlib.import_module("backend.agent_store_schema")


def _shape(root: Path) -> dict:
    store = StoryStateStore(root, project_id="alpha")
    agent = AgentStore(store)
    connection = agent._connect()
    try:
        objects = {}
        for kind, name, sql in connection.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall():
            objects[f"{kind}:{name}"] = " ".join(str(sql or "").split())
        columns = {}
        for (table,) in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall():
            columns[table] = [
                [row[1], row[2], row[3], row[5]]
                for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
            ]
        return {
            "schema_version": AgentStore.get_agent_schema_version(store),
            "objects": objects,
            "columns": columns,
        }
    finally:
        connection.close()


def test_agent_schema_module_exposes_the_moved_functions() -> None:
    module = _module()
    missing = sorted(name for name in SCHEMA_FUNCTIONS if not hasattr(module, name))
    assert missing == [], f"backend.agent_store_schema 缺少：{missing}"


def test_schema_module_does_not_import_the_store_back() -> None:
    path = REPO_ROOT / "backend" / "agent_store_schema.py"
    assert path.exists(), "schema 模块还没落地"
    imports = {
        node.module
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    offenders = sorted(m for m in imports if m.endswith("agent_store") or m.endswith("agent_store."))
    assert offenders == [], f"schema 模块回指 store：{offenders}"


def test_the_built_database_shape_is_unchanged(tmp_path) -> None:
    assert _shape(tmp_path) == GOLDEN


@pytest.mark.parametrize(
    "facade_name, module_name",
    [
        ("_agent_task_tables", "agent_task_tables"),
        ("_preflight_task_schema", "preflight_task_schema"),
        ("_create_event_recovery_tables", "create_event_recovery_tables"),
        ("_initialize_task_schema", "initialize_task_schema"),
        ("get_agent_schema_version", "agent_schema_version"),
    ],
)
def test_the_store_facade_delegates_to_the_schema_module(monkeypatch, tmp_path, facade_name, module_name) -> None:
    # The facade calls the name from *its own* module globals (that is what an import
    # binds), so the spy goes there -- patching the schema module would only prove the
    # schema module calls itself.
    import backend.agent_store as store_module

    module = _module()
    original = getattr(module, module_name)
    calls: list[tuple] = []

    def spy(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(store_module, module_name, spy)
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)
    connection = agent._connect()
    try:
        if facade_name == "get_agent_schema_version":
            AgentStore.get_agent_schema_version(store)
        else:
            getattr(AgentStore, facade_name)(connection)
    finally:
        connection.close()
    assert calls, f"AgentStore.{facade_name} 没有走进 {module_name}"


def test_initialisation_routes_through_the_module_and_is_idempotent(monkeypatch, tmp_path) -> None:
    import backend.agent_store as store_module

    original = store_module.initialize_agent_schema
    seen: list[int] = []

    def spy(connection, project_id):
        seen.append(1)
        return original(connection, project_id)

    monkeypatch.setattr(store_module, "initialize_agent_schema", spy)
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)  # __init__ -> _initialize
    assert seen, "构建 store 没有走 schema 模块的初始化"
    agent._initialize()  # second pass must stay a no-op rather than fail
    assert AgentStore.get_agent_schema_version(store) == GOLDEN["schema_version"]


def test_upgraded_vault_missing_child_runs_dependency_tools_column_is_repaired(tmp_path) -> None:
    """Legacy upgraded vaults missed `dependency_tools_json` on `agent_v2_child_runs`
    because RB02 altered `agent_v2_child_attempts` instead; re-opening must self-heal."""
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)
    connection = agent._connect()
    try:
        connection.execute("ALTER TABLE agent_v2_child_runs DROP COLUMN dependency_tools_json")
        connection.commit()
        cols_before = {
            str(r[1]) for r in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
        }
        assert "dependency_tools_json" not in cols_before
    finally:
        connection.close()

    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    conn2 = reopened._connect()
    try:
        cols_after = {
            str(r[1]) for r in conn2.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
        }
        assert "dependency_tools_json" in cols_after
    finally:
        conn2.close()
