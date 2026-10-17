from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("story timeline route unexpectedly awaited an async dependency")


def test_entity_timeline_route_uses_the_requested_project_store(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/timeline"
    assert (route_path, "GET") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    person = stores["alpha"].create_entity(kind="character", name="示例人物")
    position = stores["alpha"].create_position(label="初见", ordinal=10)
    stores["alpha"].create_event(title="初见苏荷", position_id=position["id"])

    result = _finish_route(story_records.get_story_entity_timeline(
        person["id"], project_id="alpha", position_id=position["id"]
    ))
    assert result["entity"]["id"] == person["id"]
    assert result["position"]["id"] == position["id"]
    assert result["events"] == []

    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_entity_timeline(
            person["id"], project_id="beta", position_id=position["id"]
        ))
    assert failure.value.status_code == 400


def test_entity_engine_state_route_uses_the_shared_query_service(tmp_path, monkeypatch):
    import asyncio

    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tool_schemas import QueryStoryStateArgs
    from backend.agent_tools import build_story_tool_registry
    from backend.story_engine_queries import StoryEngineQueryService

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    person = stores["alpha"].create_entity(kind="character", name="示例人物")
    position = stores["alpha"].create_position(label="渡口之后", ordinal=30)
    event = stores["alpha"].create_event(title="灯标熄灭", position_id=position["id"])
    thread = stores["alpha"].create_thread(title="失踪的账簿", entity_ids=[person["id"]])
    stores["alpha"].add_thread_node(
        thread["id"], stage="progress", event_id=event["id"], position_id=position["id"]
    )
    facts = [
        stores["alpha"].create_fact(
            subject_entity_id=person["id"],
            predicate=f"secret_{index}",
            object_value=f"秘密{index}",
        )
        for index in range(2)
    ]
    for index, fact in enumerate(facts):
        stores["alpha"].record_cognition(
            person["id"], record_type="fact", record_id=fact["id"],
            stance="knows", content=f"知道秘密{index}",
        )

    route_path = "/story/entities/{entity_id}/engine-state"
    assert any(
        route.path == route_path and "GET" in getattr(route, "methods", set())
        for route in story_records.api_router.routes
    )
    actual = _finish_route(story_records.get_story_entity_engine_state(
        person["id"], project_id="alpha", position_id=position["id"], limit=1
    ))
    expected = StoryEngineQueryService(stores["alpha"]).query_state(
        person["id"], position_id=position["id"], limit=1
    )

    assert actual == expected
    assert actual["domains"]["canonical"]["timeline"]["events"][0]["event"]["id"] == event["id"]

    agent_context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=stores["alpha"],
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
        tool_call_id="call-1",
    )
    agent_result = asyncio.run(
        build_story_tool_registry().get("query_story_state").handler(
            agent_context,
            QueryStoryStateArgs(
                entity_id=person["id"], position_id=position["id"], limit=1
            ),
        )
    )
    assert agent_result["domains"] == actual["domains"]
    assert agent_result["source_fingerprint"] == actual["source_fingerprint"]
    assert actual["coverage"]["next_cursor"]
    actual_next = _finish_route(story_records.get_story_entity_engine_state(
        person["id"], project_id="alpha", position_id=position["id"],
        limit=1, cursor=actual["coverage"]["next_cursor"],
    ))
    expected_next = StoryEngineQueryService(stores["alpha"]).query_state(
        person["id"], position_id=position["id"], limit=1,
        cursor=actual["coverage"]["next_cursor"],
    )
    assert actual_next == expected_next
