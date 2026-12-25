"""Regression gates for experimental multi-agent project lifecycle.

These gates exercise the real SQLite stores and the real backup/delete services on
throwaway vaults. They never open the author's data directory.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from backend.agent_environment import AgentEnvironment
from backend.agent_simulations import SimulationStore
from backend.bootstrap.config import ConfigSnapshot
from backend.bootstrap.runtime import AppRuntime
from backend.project_service import create_project, delete_project
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_simulation_rules import SimulationCastMember
from backend.story_state import StoryStateStore


def _runtime(root: Path) -> AppRuntime:
    snapshot = ConfigSnapshot(
        _values={
            "storage": {"notes_dir": str(root), "plugins_dir": str(root / "plugins")},
            "authentication": {"enabled": False},
            "server": {},
        },
        config_path=root / "config.yaml",
        version_path=None,
        project_id="default",
        demo_mode=False,
        options={},
    )
    runtime = AppRuntime(snapshot)
    runtime.simulation_store = SimulationStore(root / ".storyide" / "simulations.sqlite3")
    return runtime


def _catalog(root: Path) -> StoryStateStore:
    catalog = StoryStateStore(root, project_id="default")
    catalog.get_project()
    return catalog


def _room(store: SimulationStore, project_id: str, title: str) -> str:
    cast = (SimulationCastMember(actor_id="analyst", role_kind="analyst", name="审校"),)
    return store.create_binding(
        project_id=project_id,
        group_id=f"grp_{project_id}",
        title=title,
        topology_kind="round_robin",
        max_rounds=1,
        cast=cast,
        scene_goal=f"{project_id} 的私有场景",
    )["group_id"]


def _notes(root: Path, project_id: str) -> Path:
    if project_id == "default":
        return root
    return root / ".storyide" / "projects" / project_id / "notes"


def test_project_backup_restores_only_its_simulation_and_agent_environment(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    catalog = _catalog(vault)
    catalog.create_project(project_id="novel", name="Novel")
    catalog.create_project(project_id="other", name="Other")
    sims = SimulationStore(vault / ".storyide" / "simulations.sqlite3")
    _room(sims, "novel", "Novel 私有推演")
    _room(sims, "other", "Other 不应出现在备份")
    agent = sims.create_agent(project_id="novel", name="Novel 私有智能体")
    other_agent = sims.create_agent(project_id="other", name="Other agent", agent_id=agent["agent_id"])
    notes = _notes(vault, "novel")
    notes.mkdir(parents=True, exist_ok=True)
    env = AgentEnvironment(notes, agent["agent_id"])
    env.ensure_initialized(agent)
    env.write_working_memory("NOVEL_PRIVATE_MEMORY")
    env.write_private_skill("novel-private", "# 只给 Novel")
    # The other project's same-id agent environment must not enter this archive.
    other_notes = _notes(vault, "other")
    other_notes.mkdir(parents=True, exist_ok=True)
    other_env = AgentEnvironment(other_notes, other_agent["agent_id"])
    other_env.ensure_initialized(other_agent)
    other_env.write_working_memory("OTHER_PRIVATE_MEMORY")

    artifact = vault / "novel.zip"
    create_story_backup(StoryStateStore(vault, project_id="novel"), notes, artifact)
    with zipfile.ZipFile(artifact) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
    assert "simulations.sqlite3" in names
    assert any(name.startswith("agent-env/custom/") for name in names)
    assert manifest["simulation_counts"]["story_simulation_bindings"] == 1
    assert b"OTHER_PRIVATE_MEMORY" not in artifact.read_bytes()

    restored = tmp_path / "restored"
    restore_story_backup(artifact, restored, project_id="novel")
    restored_sims = SimulationStore(restored / ".storyide" / "simulations.sqlite3")
    assert [r["title"] for r in restored_sims.list_bindings("novel")] == ["Novel 私有推演"]
    assert restored_sims.list_bindings("other") == []
    assert [a["name"] for a in restored_sims.list_agents("novel")] == ["Novel 私有智能体"]
    assert restored_sims.list_agents("other") == []
    restored_notes = _notes(restored, "novel")
    restored_env = AgentEnvironment(restored_notes, agent["agent_id"])
    assert restored_env.read_working_memory() == "NOVEL_PRIVATE_MEMORY"
    assert [s["name"] for s in restored_env.list_private_skills()] == ["novel-private"]
    assert other_notes.exists()


def test_project_deletion_cleans_simulations_and_recreation_does_not_revive_them(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    runtime = _runtime(vault)
    create_project(runtime, {"project_id": "alpha", "name": "Alpha"})
    create_project(runtime, {"project_id": "beta", "name": "Beta"})
    sims = runtime.simulation_store
    _room(sims, "alpha", "Alpha 旧房间")
    _room(sims, "beta", "Beta 保留房间")
    old_agent = sims.create_agent(project_id="alpha", name="Alpha 旧智能体")
    keep_agent = sims.create_agent(project_id="beta", name="Beta 保留智能体")
    env = AgentEnvironment(_notes(vault, "alpha"), old_agent["agent_id"])
    env.ensure_initialized(old_agent)
    env.write_working_memory("ALPHA_OLD_PRIVATE_MEMORY")
    keep_env = AgentEnvironment(_notes(vault, "beta"), keep_agent["agent_id"])
    keep_env.ensure_initialized(keep_agent)
    keep_env.write_working_memory("BETA_KEEP_MEMORY")

    deleted = delete_project(runtime, "alpha", {"confirm": True})
    assert deleted["deleted"] is True
    assert sims.get_binding("alpha", "grp_alpha") is None
    assert sims.list_agents("alpha") == []
    assert sims.get_binding("beta", "grp_beta") is not None
    assert [a["name"] for a in sims.list_agents("beta")] == ["Beta 保留智能体"]
    assert not env.root.exists()
    assert keep_env.read_working_memory() == "BETA_KEEP_MEMORY"

    create_project(runtime, {"project_id": "alpha", "name": "Alpha 重建"})
    assert sims.list_bindings("alpha") == []
    assert sims.list_agents("alpha") == []
    assert not AgentEnvironment(_notes(vault, "alpha"), old_agent["agent_id"]).working_memory_path.exists()


def test_deleting_a_room_clears_harness_tasks_inputs_events_and_budget_rows(tmp_path: Path) -> None:
    import asyncio
    from backend.agent_simulation_runner import SimulationRunner

    async def test():
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            async def inv(actor, messages, context):
                return {"public_text": "reply", "converge": True}
            runner = SimulationRunner(store, actor_invoker=inv)
            room = await runner.create_room(project_id="alpha", title="T", topology_kind="fanout_gather", max_rounds=1, cast=[{"actor_id":"director","role_kind":"director","name":"D"},{"actor_id":"a","role_kind":"analyst","name":"A"}])
            gid = room["group_id"]
            assert store.delete_binding("alpha", gid) is True
            for table in ("tasks", "inputs", "outbox", "claim_counters", "inbox_counters", "task_claims", "budgets", "runs", "events", "groups", "group_snapshots", "group_actors", "peer_messages", "leases", "blackboard_entries"):
                cols = {str(r[1]) for r in store._meta_conn.execute(f'PRAGMA table_info("{table}")').fetchall()}
                if "namespace" in cols:
                    remaining = store._meta_conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE namespace = ?', ("alpha",)).fetchone()[0]
                    assert remaining == 0, table
        finally:
            store.close()

    asyncio.run(test())
