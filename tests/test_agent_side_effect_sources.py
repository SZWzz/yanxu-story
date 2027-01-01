"""Side effects from a group-chat reply depend on the author run and live grants."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.agent_goal_launcher import AgentServiceRoundLauncher
from backend.agent_environment import AgentEnvironment
from backend.agent_simulation_runner import SimulationRunner
from backend.agent_simulations import SimulationStore
from backend.story_simulation_rules import SimulationCastMember
from tests.test_group_chat import _make_room
from tests.test_group_chat_proposals import _FakeStoryStore


@pytest.mark.parametrize(("text", "change", "expected"), [
    ("只讨论，不要保存。", "", ["denied", "denied"]),
    ("不要创建提案。", "", ["denied", "denied"]),
    ("不要更新资料，可以保存蓝图。", "", ["denied", "staged"]),
    ("整理资料和蓝图提案。", "revoked", ["denied", "denied"]),
    ("整理资料和蓝图提案。", "disabled", ["denied", "denied"]),
    ("整理资料和蓝图提案。", "removed", ["denied", "denied"]),
    ("整理资料和蓝图提案。", "budget", ["denied", "denied"]),
    ("整理资料和蓝图提案。", "", ["staged", "staged"]),
])
def test_group_chat_rechecks_before_staging_json(tmp_path, text, change, expected):
    async def run():
        store = SimulationStore(tmp_path / "simulation.sqlite3")
        story = _FakeStoryStore()
        actor = {"allowed_tools": ["propose_story_changes", "propose_blueprint_changes"], "enabled": True}
        actors = {"continuity": actor}

        async def reply(member, messages, context):
            if change == "revoked":
                actor["allowed_tools"] = []
            if change == "disabled":
                actor["enabled"] = False
            if change == "removed":
                actors.pop("continuity")
            return {
                "public_text": "讨论两条线索。", "model_requests_used": 99 if change == "budget" else 1,
                "proposals": [
                    {"type": "entity_create", "kind": "world_rule", "name": "钟声"},
                    {"type": "blueprint_proposal", "scope_key": "book", "content": {"premise": "钟声"}},
                ],
            }

        try:
            runner = SimulationRunner(
                store, actor_invoker=reply, agent_meta_loader=lambda _, key: actors.get(key),
                story_store_loader=lambda _: story,
            )
            gid = await _make_room(store, runner)
            await runner.send_message(project_id="proj-1", group_id=gid, text=text, mention_actor_ids=["continuity"])
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            message, = [event["value"] for event in events if event["value"].get("event_type") == "actor_message"]
            assert [item["status"] for item in message["staged_proposals"]] == expected
            assert len(story.proposals) == (expected[0] == "staged")
            assert len(story.bp.staged) == (expected[1] == "staged")
        finally:
            store.close()

    asyncio.run(run())


def test_cancelled_goal_never_submits_a_new_turn():
    class Service:
        async def start_message_submission(self, *args, **kwargs):
            pytest.fail("a cancelled goal was dispatched")

    launcher = AgentServiceRoundLauncher(Service(), "alpha", "group")
    result = asyncio.run(launcher.launch(
        SimpleNamespace(max_rounds=1, objective="核对人物", rounds_started=1, goal_id="g"),
        1, "run-1", cancellation=SimpleNamespace(cancelled=True),
    ))
    assert result.stop_code == "cancelled"


@pytest.mark.parametrize("change", ["no_write", "downgrade", "disabled", "skip", "ok"])
def test_group_memory_honors_author_and_live_member_policy(tmp_path, monkeypatch, change):
    from backend.http.routers import simulations as router

    store = SimulationStore(tmp_path / "room.sqlite3")
    agent = store.create_agent(project_id="alpha", name="读者", role_kind="analyst",
                               context_policy={"memory_write_mode": "auto"})
    member = SimulationCastMember(actor_id=agent["agent_id"], role_kind="analyst", name="读者")
    monkeypatch.setattr(router, "simulation_store_for_runtime", lambda: store)
    monkeypatch.setattr(router, "get_story_store", lambda _: object())
    monkeypatch.setattr(router, "_agent_env", lambda _, key, project: AgentEnvironment(tmp_path, key))
    monkeypatch.setattr(router, "resolve_endpoint_for_agent", lambda *a, **kw: {
        "provider": "fixture", "model": "fixture", "base_url": "", "api_key": "", "endpoint_kind": "",
        "timeout_seconds": 5, "context_window": 32000, "max_output_tokens": 512,
    })

    class Provider:
        def __init__(self, **kwargs):
            pass

        def generate(self, request):
            if change == "downgrade":
                store.update_agent("alpha", member.actor_id, context_policy={"memory_write_mode": "ask"})
            if change == "disabled":
                store.update_agent("alpha", member.actor_id, enabled=False)
            return SimpleNamespace(text=json.dumps({
                "public_text": "观察到一处细节。", "memory_note": "桥上有钟。", "skip": change == "skip",
            }))

    monkeypatch.setattr(router, "OpenAICompatibleProvider", Provider)
    try:
        invoke = router._default_actor_invoker("alpha", member)
        asyncio.run(invoke(member, [{"role": "user", "content": "看看第三章"}], {
            "room_mode": "group_chat", "author_constraints": ("no_write",) if change == "no_write" else (),
        }))
        assert len(AgentEnvironment(tmp_path, member.actor_id).list_facts()) == (change == "ok")
    finally:
        store.close()


@pytest.mark.parametrize("change", ["disabled", "deployment", "new_version", "revoked", "publisher"])
def test_plugin_declaration_cannot_dispatch_to_a_replacement(tmp_path, monkeypatch, change):
    from backend.agent_tool_outcomes import ToolRejected
    from tests.test_plugin_system import _echo_tool, _rewrite_installed, install_package, manager_for

    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "1")
    plugins = tmp_path / "plugins"
    package = install_package(plugins, "author_tools", permissions=["notes:read", "agent:tools"],
                              tools=[_echo_tool()])
    manager = manager_for(plugins)
    definition, = manager.agent_tool_definitions()
    if change == "disabled":
        manager.disable_plugin("author_tools")
    elif change == "deployment":
        monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "0")
    else:
        path = package / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if change == "new_version":
            manifest["version"] = "2.0.0"
        elif change == "publisher":
            manifest["publisher"] = "Different Publisher"
        else:
            manifest["permissions"] = ["agent:tools"]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        _rewrite_installed(package, manifest)
        manager.reload()

    with pytest.raises(ToolRejected):
        asyncio.run(definition.handler(SimpleNamespace(project_id="alpha"), {"text": "test"}))
    assert manager.get("author_tools").process is None
