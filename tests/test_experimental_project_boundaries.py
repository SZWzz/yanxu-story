"""Project existence and environment isolation gates for experimental agents."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.agent_environment import AgentEnvironment, DEFAULT_AGENT_ENV_ID
from backend.agent_simulations import SimulationStore
from backend.bootstrap.config import ConfigSnapshot
from backend.bootstrap.runtime import AppRuntime, bind_runtime, reset_runtime
from backend.http.routers import simulations as sim_router
from backend.story_state import StoryStateStore


@pytest.fixture()
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppRuntime:
    vault = tmp_path / "vault"
    vault.mkdir()
    snapshot = ConfigSnapshot(
        _values={
            "storage": {"notes_dir": str(vault), "plugins_dir": str(vault / "plugins")},
            "authentication": {"enabled": False},
            "server": {},
        },
        config_path=vault / "config.yaml",
        version_path=None,
        project_id="default",
        demo_mode=False,
        options={},
    )
    rt = AppRuntime(snapshot)
    rt.simulation_store = SimulationStore(vault / ".storyide" / "simulations.sqlite3")
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda runtime=None: rt.simulation_store)
    monkeypatch.setattr(sim_router, "get_story_store", lambda project_id=None: StoreForRuntime(rt, project_id))
    monkeypatch.setattr(sim_router, "_list_installed_plugins_safe", lambda: [])
    token = bind_runtime(rt)
    try:
        yield rt
    finally:
        reset_runtime(token)
        rt.simulation_store.close()


class StoreForRuntime:
    """Adapt the router's get_story_store seam while checking real project existence."""

    def __init__(self, runtime: AppRuntime, project_id: str | None) -> None:
        self.runtime = runtime
        self.project_id = project_id or runtime.project_id
        context = self.runtime.project_contexts.get(self.runtime.vault_root, self.project_id)
        context.story_store.get_project(create_if_missing=False)
        self._store = context.story_store

    def __getattr__(self, name: str):
        return getattr(self._store, name)


def _notes(runtime: AppRuntime, project_id: str) -> Path:
    if project_id == "default":
        return runtime.vault_root
    return runtime.vault_root / ".storyide" / "projects" / project_id / "notes"


def test_ghost_project_cannot_write_or_read_default_agent(runtime: AppRuntime) -> None:
    actual = AgentEnvironment(runtime.vault_root, DEFAULT_AGENT_ENV_ID)
    actual.ensure_initialized()
    actual.write_soul("REAL DEFAULT SOUL")
    with pytest.raises(Exception):
        sim_router.update_agent("ghost-missing", "default", sim_router.UpdateAgentBody(soul_md="GHOST WROTE"))
    assert actual.read_soul() == "REAL DEFAULT SOUL"
    with pytest.raises(Exception):
        sim_router.read_agent_environment_file("ghost-missing", "default", "profile.json")


def test_custom_agent_environment_is_scoped_to_project_and_cleaned_in_place(runtime: AppRuntime) -> None:
    catalog = StoryStateStore(runtime.vault_root, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="novel", name="Novel")
    store = runtime.simulation_store
    created = sim_router.create_agent("novel", sim_router.CreateAgentBody(name="Novel agent", persona_prompt="NOVEL_SOUL"))
    aid = created["agent_id"]
    notes = _notes(runtime, "novel")
    scoped = notes / ".storyide" / "agents" / aid
    shared = runtime.vault_root / ".storyide" / "agents" / aid
    assert scoped.is_dir()
    assert not shared.exists()
    env = AgentEnvironment(notes, aid)
    assert "NOVEL_SOUL" in env.read_soul()
    imported = sim_router.import_agent_config(
        "novel",
        sim_router.ImportAgentBody(payload={
            "name": "Imported", "persona_prompt": "IMPORTED_SOUL",
            "memory": {"working_md": "IMPORTED_MEMORY"},
            "private_skills": [{"name": "secret-skill", "content": "# Imported"}],
        }),
    )
    imported_env = AgentEnvironment(notes, imported["agent_id"])
    assert imported_env.read_working_memory() == "IMPORTED_MEMORY"
    assert [s["name"] for s in imported_env.list_private_skills()] == ["secret-skill"]
    assert not (runtime.vault_root / ".storyide" / "agents" / imported["agent_id"]).exists()

    # A non-default project's same-id environment must not be visible to another project.
    raw_scoped = pathlib_path(env.root)
    assert raw_scoped
    runtime.simulation_store.create_agent(project_id="other", name="Other", agent_id=imported["agent_id"])
    other_env = AgentEnvironment(_notes(runtime, "other"), imported["agent_id"])
    assert other_env.read_working_memory() == ""
    other_notes = _notes(runtime, "other")
    other_notes.mkdir(parents=True, exist_ok=True)
    sim_router.update_agent("novel", aid, sim_router.UpdateAgentBody(soul_md="UPDATED_SOUL"))
    assert "UPDATED_SOUL" in env.read_soul()
    assert not shared.exists()
    assert not (runtime.vault_root / ".storyide" / "agents" / imported["agent_id"]).exists()
    sim_router.delete_agent("novel", aid)
    assert not scoped.exists()
    assert env2_memory(other_notes, imported["agent_id"]) == ""


def pathlib_path(value: Path) -> str:
    return str(value)


def env2_memory(notes: Path, agent_id: str) -> str:
    path = notes / ".storyide" / "agents" / agent_id / "memory" / "working.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_project_routes_reject_unknown_project_before_shared_pool_mutation(runtime: AppRuntime) -> None:
    from backend.provider_credentials import get_provider_profile

    with pytest.raises(Exception) as exc_info:
        sim_router.update_provider_pool_entry(
            "ghost-missing", "deepseek", sim_router.ProviderPoolUpdateBody(disabled=True, default_model="ghost"),
        )
    assert "ghost" not in str(get_provider_profile("deepseek").get("model") or "")
