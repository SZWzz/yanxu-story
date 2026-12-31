"""Project existence and environment isolation gates for experimental agents."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.agent_environment import AgentEnvironment, DEFAULT_AGENT_ENV_ID
from backend.agent_simulations import SimulationStore
from backend.bootstrap.config import ConfigSnapshot
from backend.bootstrap.runtime import AppRuntime, bind_runtime, reset_runtime
from backend.http.routers import simulations as sim_router
from backend.story_state import StoryStateError, StoryStateStore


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


def test_in_flight_agent_keeps_its_original_vault_after_a_switch(runtime: AppRuntime, tmp_path: Path):
    from backend.agent_host import get_story_agent_service

    original = runtime.vault_root
    old = get_story_agent_service()
    old.store_provider("default").get_project()
    old.store_provider("default").create_project(project_id="novel", name="旧库")
    new = tmp_path / "another"
    runtime.config["storage"]["notes_dir"] = str(new)
    current = get_story_agent_service()
    current.store_provider("default").get_project()
    current.store_provider("default").create_project(project_id="novel", name="新库")

    # A running task can resolve its notes or settings long after the switch.
    for service, vault, label in ((old, original, "旧库"), (current, new, "新库")):
        assert service.store_provider("novel").get_project()["name"] == label
        assert service.notes_root_provider("novel") == vault / ".storyide/projects/novel/notes"
        assert service.semantic_settings_store_provider().vault_root == vault
        with pytest.raises(StoryStateError, match="project not found"):
            service.store_provider("missing")


def test_agent_host_refuses_to_reuse_a_deleted_project(runtime):
    from backend.agent_host import get_story_agent_service
    from backend.project_service import create_project, delete_project

    create_project(runtime, {"project_id": "novel", "name": "原项目"})
    service = get_story_agent_service()
    service.create_session("novel", title="原会话")
    delete_project(runtime, "novel", {"confirm": True})

    with pytest.raises(StoryStateError, match="project not found"):
        service.create_session("novel", title="不应留在库中")

    create_project(runtime, {"project_id": "novel", "name": "新项目"})
    assert service.list_sessions("novel")["sessions"] == []


@pytest.mark.parametrize("wake", ["restart", "slot_released"])
def test_deleted_project_cannot_interrupt_recovery_of_other_projects(runtime, monkeypatch, wake):
    import asyncio

    from backend.agent_host import get_story_agent_service
    from backend.project_service import create_project, delete_project

    service = get_story_agent_service()
    for pid in ("gone", "live"):
        create_project(runtime, {"project_id": pid, "name": pid})
        session = service.create_session(pid, title=pid)
    service._store("live").create_turn(session["id"], request_id="queued", prompt="hello")
    delete_project(runtime, "gone", {"confirm": True})
    scheduled = []
    monkeypatch.setattr(service, "_schedule_turn", lambda pid, *args, **kwargs: scheduled.append(pid))

    async def recover():
        try:
            if wake == "restart":
                await service.start()
            else:
                for pid in tuple(service._stores):
                    service._schedule_queued_attempts(pid)
        finally:
            await service.shutdown()

    asyncio.run(recover())
    assert scheduled == ["live"]
    assert "gone" not in service._stores
    with pytest.raises(StoryStateError, match="project not found"):
        service.list_sessions("gone")


def test_agent_host_rejects_a_store_from_another_project_before_caching(tmp_path):
    from backend.agent_service import AgentService
    from backend.agent_store import AgentConflict, AgentStore

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _: alpha, lambda _: tmp_path)
    with pytest.raises(AgentConflict, match="project"):
        service.create_session("beta")
    assert "beta" not in service._stores
    assert not AgentStore(alpha).list_sessions()["sessions"]


def test_agent_host_does_not_mix_an_existing_journal_with_a_new_vault(tmp_path):
    from backend.agent_service import AgentService
    from backend.agent_store import AgentConflict

    current = StoryStateStore(tmp_path / "old", project_id="alpha")
    service = AgentService(lambda _: current, lambda _: current.vault_root)
    service.create_session("alpha", title="旧库")
    current = StoryStateStore(tmp_path / "new", project_id="alpha")
    with pytest.raises(AgentConflict, match="vault"):
        service.list_sessions("alpha")


@pytest.mark.asyncio
async def test_switching_back_to_a_vault_keeps_one_task_owner_and_shuts_down_every_owner(
    runtime, tmp_path, monkeypatch,
):
    from backend.agent_host import get_story_agent_service
    from backend.bootstrap.lifecycle import LifecycleHooks, create_lifespan

    def noop(*_):
        pass

    hooks = LifecycleHooks(
        prepare_directories=noop, start_plugins=noop, stop_plugins=noop, sweep_archives=noop,
        recover_story_jobs=noop, start_note_index=noop, recover_story_agents=noop,
    )
    closed = []
    original = runtime.vault_root
    other = tmp_path / "other"
    other.mkdir()

    async def failing_shutdown():
        closed.append("first")
        raise RuntimeError("fault during cleanup")

    async def second_shutdown():
        closed.append("second")

    async with create_lifespan(runtime, hooks)(None):
        first = get_story_agent_service()
        monkeypatch.setattr(first, "shutdown", failing_shutdown)
        runtime.config["storage"]["notes_dir"] = str(other)
        second = get_story_agent_service()
        monkeypatch.setattr(second, "shutdown", second_shutdown)
        runtime.config["storage"]["notes_dir"] = str(original)
        current = get_story_agent_service()

    assert sorted(closed) == ["first", "second"]
    assert current is first
    assert runtime.agent_service is None
    assert get_story_agent_service() is not first


def test_switching_vaults_does_not_keep_the_previous_agent_catalog(runtime: AppRuntime, tmp_path: Path):
    from backend.agent_simulations import simulation_store_for_runtime

    old = simulation_store_for_runtime(runtime)
    old.create_agent(project_id="default", agent_id="editor", name="旧库编辑")
    runtime.config["storage"]["notes_dir"] = str(tmp_path / "another")
    current = simulation_store_for_runtime(runtime)
    try:
        assert current.get_agent("default", "editor") is None
        assert current.path == tmp_path / "another" / ".storyide" / "simulations.sqlite3"
    finally:
        if current is not old:
            old.close()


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
