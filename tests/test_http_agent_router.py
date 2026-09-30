from __future__ import annotations

import asyncio
import ast
from pathlib import Path


def test_agent_routes_live_in_a_main_independent_router():
    from backend.http.routers.agent import api_router

    routes = api_router.routes
    assert len(routes) == 46
    paths = {route.path for route in routes}
    assert "/agent/memory" in paths
    assert "/agent/tasks" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/operations/{operation_id}/reconcile" in paths
    assert all(route.path.startswith("/agent/") for route in routes)
    registrations = [
        (route.path, method)
        for route in routes
        for method in (route.methods or [])
    ]
    assert len(registrations) == len(set(registrations))

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/agent.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_agent_route_handlers_from_the_router():
    from backend import main
    from backend.http.routers import agent

    for name in (
        "get_agent_memory",
        "create_agent_session",
        "send_agent_message",
        "stream_agent_events",
        "cancel_agent_turn",
        "reconcile_agent_operation",
    ):
        assert getattr(main, name) is getattr(agent, name)


def test_agent_event_stream_openapi_declares_sse_media_type():
    from backend.main import app

    response_content = app.openapi()["paths"][
        "/api/agent/sessions/{session_id}/events/stream"
    ]["get"]["responses"]["200"]["content"]
    assert "text/event-stream" in response_content


def test_agent_event_stream_replays_after_cursor_and_stops_on_disconnect(monkeypatch):
    from starlette.requests import Request

    from backend.http.routers import agent

    calls: list[tuple] = []

    class EventService:
        def resolve_event_stream_context(self, project_id, session_id, *, after, cursor):
            calls.append(("context", project_id, session_id, after, cursor))
            return {"resume_after": after, "epoch": "epoch-test"}

        async def events_stream(self, project_id, session_id, *, after, cursor):
            calls.append(("stream", project_id, session_id, after, cursor))
            try:
                yield {"sequence": after + 1, "type": "assistant_message_delta", "text": "one"}
                yield {"sequence": after + 2, "type": "assistant_message_delta", "text": "two"}
            finally:
                calls.append(("closed",))

        def encode_event_cursor(self, project_id, session_id, epoch, sequence):
            calls.append(("encode", project_id, session_id, epoch, sequence))
            return f"cursor-{sequence}"

    monkeypatch.setattr(agent, "get_story_agent_service", lambda: EventService())

    async def exercise():
        receives = 0

        async def receive():
            nonlocal receives
            receives += 1
            if receives == 1:
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.disconnect"}

        path = "/api/agent/sessions/session-1/events/stream"
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("127.0.0.1", 8000),
        }
        request = Request(scope, receive)
        response = await agent.stream_agent_events(
            "session-1",
            request,
            project_id="alpha",
            after=41,
        )
        chunks = [chunk async for chunk in response.body_iterator]
        return response, chunks

    response, chunks = asyncio.run(exercise())

    assert response.media_type == "text/event-stream"
    assert calls == [
        ("context", "alpha", "session-1", 41, None),
        ("stream", "alpha", "session-1", 41, None),
        ("encode", "alpha", "session-1", "epoch-test", 42),
        ("closed",),
    ]
    assert chunks == [
        'id: cursor-42\nevent: assistant_message_delta\ndata: {"sequence":42,"type":"assistant_message_delta","text":"one"}\n\n'
    ]
