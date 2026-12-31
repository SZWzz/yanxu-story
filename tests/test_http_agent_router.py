from __future__ import annotations

import asyncio
import ast
import threading
from pathlib import Path

import pytest


def test_agent_routes_live_in_a_main_independent_router():
    from backend.http.routers.agent import api_router

    routes = api_router.routes
    # 64 条是本轮之前的路由数；SA04 新增两条（单孩子取消、长结论分片读回），故 66。
    # 2026-12-10 记忆三层新增三条（账户层/项目层的增、改、删），故 69。
    # 2026-12-17 技能设置页新增四条（列表 / 查看 / 预览 / 应用），故 78。
    # 2026-12-17 技能设置页新增安装三条（上传 / 预览 / 安装），故 81。
    # 2026-12-21 技能商店宿主接口三条（SkillHub 搜索 / 下载检查 / AI 适配建议），故 84。
    # 2026-12-28 下线 17 条多目标任务路由（/agent/tasks*），新增 2 条团队协作路由，故 69。
    # 2026-12-29 新增子任务 transcript 读取路由（.../child-runs/{child_run_id}/transcript），故 70。
    # 2026-12-30 新增剧情图成果暂存为待审正文的入口。
    # 子代理对话支持作者直接追问。
    assert len(routes) == 72
    question = "/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/messages"
    assert [route.methods for route in routes if route.path == question] == [{"POST"}]
    draft = "/agent/sessions/{session_id}/artifacts/{artifact_id}/stage-draft"
    assert [route.methods for route in routes if route.path == draft] == [{"POST"}]
    paths = {route.path for route in routes}
    assert "/agent/context-suggestions" in paths
    assert "/agent/memory" in paths
    assert "/agent/tasks" not in paths
    assert "/agent/sessions/{session_id}/team-collaboration" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/transcript" in paths
    assert "/agent/sessions/{session_id}/context-compressions" in paths
    assert "/agent/sessions/{session_id}/context-compressions/latest" in paths
    assert "/agent/sessions/{session_id}/context-compressions/{operation_id}/confirm" in paths
    assert "/agent/sessions/{session_id}/submissions/{request_id}" in paths
    assert "/agent/sessions/{session_id}/submissions/{request_id}/cancel" in paths
    assert "/agent/sessions/{session_id}/submissions/{request_id}/retry" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/cancel" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/result" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/operations/{operation_id}/reconcile" in paths
    assert "/agent/sessions/{session_id}/artifacts/{artifact_id}/continue" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/regenerate" in paths
    # HA05：作者取消这一回合的只读子任务（界面 Timeline 的取消入口）。
    assert "/agent/sessions/{session_id}/turns/{turn_id}/child-runs/cancel" in paths
    # 技能商店与 AI 适配建议（2026-12-21）：搜索、暂存检查与建议均不经 shell。
    assert "/agent/skills/store/search" in paths
    assert "/agent/skills/store/inspect" in paths
    assert "/agent/skills/install/adapt" in paths
    assert "/agent/sessions/{session_id}/turns/{turn_id}/attempts/{attempt_id}/feedback" in paths
    assert all(route.path.startswith("/agent/") for route in routes)
    registrations = [
        (route.path, method)
        for route in routes
        for method in (route.methods or [])
    ]
    assert len(registrations) == len(set(registrations))
    assert ("/agent/sessions/{session_id}/turns/{turn_id}/regenerate", "POST") in registrations
    assert (
        "/agent/sessions/{session_id}/turns/{turn_id}/attempts/{attempt_id}/feedback",
        "PUT",
    ) in registrations

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/agent.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_message_submission_returns_queryable_202_and_cancel_fences_background_work(monkeypatch, tmp_path):
    from backend import main
    from backend.agent_service import AgentService
    from backend.http.routers import agent
    from backend.project_context import ProjectContextRegistry
    from backend.story_state import StoryStateStore
    from fastapi.testclient import TestClient

    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    service = AgentService(lambda _project_id: story, lambda _project_id: notes)
    monkeypatch.setattr(agent, "get_story_agent_service", lambda: service)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(notes))
    monkeypatch.setattr(main, "_project_contexts", ProjectContextRegistry(default_project_id="alpha"))
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    original_submit = service.submit_message

    async def blocked_submit(*args, **kwargs):
        started.set()
        try:
            await asyncio.to_thread(release.wait, 5)
            return await original_submit(*args, **kwargs)
        finally:
            finished.set()

    service.submit_message = blocked_submit
    with TestClient(main.app) as client:
        created = client.post("/api/agent/sessions?project_id=alpha", json={})
        assert created.status_code == 200, created.text
        session_id = created.json()["id"]

        accepted = client.post(
            f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
            json={"request_id": "async-http", "content": "长时间准备的提交", "context": {"context_version": 2}},
        )
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["turn"] is None
        assert accepted.json()["submission"]["status"] == "preparing"
        assert started.wait(2)

        queried = client.get(
            f"/api/agent/sessions/{session_id}/submissions/async-http?project_id=alpha"
        )
        assert queried.status_code == 200, queried.text
        assert queried.json()["status"] == "preparing"
        assert queried.json()["turn"] is None

        canceled = client.post(
            f"/api/agent/sessions/{session_id}/submissions/async-http/cancel?project_id=alpha"
        )
        assert canceled.status_code == 200, canceled.text
        assert canceled.json()["submission"]["status"] == "canceled"
        assert finished.wait(2)
        release.set()

    assert service._store("alpha").find_turn_by_request(session_id, "async-http") is None


def test_context_compression_http_preview_cancel_and_confirm(monkeypatch, tmp_path):
    from backend import main
    from backend.ai import update_model_settings
    from backend.agent_service import AgentService
    from backend.http.routers import agent
    from backend.story_state import StoryStateStore
    from core_script import core_script
    from fastapi.testclient import TestClient

    story_store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    update_model_settings(
        story_store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="compression-http-test-secret",
    )
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: core_script(output_text="压缩预览摘要。"),
    )
    monkeypatch.setattr(agent, "get_story_agent_service", lambda: service)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})
    context = {"scope": "author"}
    history = [
        {"role": "user", "content": "保留灯塔和父亲的信。"},
        {"role": "assistant", "content": "主角决定前往灯塔。"},
    ]

    with TestClient(main.app) as client:
        created = client.post("/api/agent/sessions?project_id=alpha", json={})
        assert created.status_code == 200, created.text
        session_id = created.json()["id"]
        service._store("alpha").update_session_history(session_id, history)

        canceled_preview = client.post(
            f"/api/agent/sessions/{session_id}/context-compressions?project_id=alpha",
            json={"operation_id": "compress-cancel", "context": context},
        )
        assert canceled_preview.status_code == 200, canceled_preview.text
        canceled = client.post(
            f"/api/agent/sessions/{session_id}/context-compressions/compress-cancel/cancel?project_id=alpha",
            json={},
        )
        assert canceled.status_code == 200, canceled.text
        assert canceled.json()["status"] == "canceled"
        assert service._store("alpha").get_context_checkpoint(session_id) is None

        preview = client.post(
            f"/api/agent/sessions/{session_id}/context-compressions?project_id=alpha",
            json={"operation_id": "compress-confirm", "context": context},
        )
        assert preview.status_code == 200, preview.text
        operation = preview.json()
        assert operation["status"] == "preview_ready"
        assert operation["summary"] == "压缩预览摘要。"
        latest = client.get(
            f"/api/agent/sessions/{session_id}/context-compressions/latest?project_id=alpha"
        )
        assert latest.status_code == 200, latest.text
        assert latest.json()["operation_id"] == "compress-confirm"
        fetched = client.get(
            f"/api/agent/sessions/{session_id}/context-compressions/compress-confirm?project_id=alpha"
        )
        assert fetched.status_code == 200, fetched.text
        assert fetched.json()["operation_id"] == "compress-confirm"
        confirmed = client.post(
            f"/api/agent/sessions/{session_id}/context-compressions/compress-confirm/confirm?project_id=alpha",
            json={"expected_checkpoint_version": 0, "context": context},
        )
        confirmed_retry = client.post(
            f"/api/agent/sessions/{session_id}/context-compressions/compress-confirm/confirm?project_id=alpha",
            json={"expected_checkpoint_version": 0, "context": context},
        )

    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "confirmed"
    assert confirmed_retry.status_code == 200, confirmed_retry.text
    assert confirmed_retry.json()["operation_id"] == "compress-confirm"
    assert service._store("alpha").get_context_checkpoint(session_id)["version"] == 1
    assert service._store("alpha").get_session(session_id)["message_history"] == history


def _agent_test_runtime(tmp_path):
    from backend.bootstrap.config import ConfigSnapshot
    from backend.bootstrap.runtime import AppRuntime

    snapshot = ConfigSnapshot(
        _values={"storage": {"notes_dir": str(tmp_path)}},
        config_path=tmp_path / "config.yaml",
        version_path=None,
        project_id="alpha",
        demo_mode=False,
        options={},
    )
    return AppRuntime(snapshot)


def test_agent_event_route_refuses_cross_project_session_ids(monkeypatch, tmp_path):
    from backend.agent_service import AgentService
    from backend.http.routers import agent
    from backend.story_state import StoryStateStore
    from fastapi import HTTPException

    vault = tmp_path / "vault"
    stores = {
        project_id: StoryStateStore(vault, project_id=project_id)
        for project_id in ("alpha", "beta")
    }
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: vault)
    monkeypatch.setattr(agent, "get_story_agent_service", lambda: service)

    session = service.create_session("alpha")
    session_id = session["id"]
    alpha_store = service._store("alpha")
    turn = alpha_store.create_turn(session_id, request_id="event-scope", prompt="隔离测试")
    attempt = alpha_store.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    event = alpha_store.append_event(
        session_id,
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type="capability_status_changed",
        status="running",
        payload={"request_id": "request-alpha", "declaration_state": "queued"},
    )

    alpha = asyncio.run(agent.list_agent_events(session_id, project_id="alpha"))
    with pytest.raises(HTTPException) as beta:
        asyncio.run(agent.list_agent_events(session_id, project_id="beta"))

    assert event["id"] in {row["id"] for row in alpha["events"]}
    assert beta.value.status_code == 404


def test_context_suggestions_are_bounded_project_local_and_include_blueprint_alignment(monkeypatch, tmp_path):
    from backend.http.routers import agent

    runtime = _agent_test_runtime(tmp_path)
    alpha = runtime.project_contexts.get(tmp_path, "alpha").story_store
    alpha.create_project(project_id="beta", name="Beta")
    beta = runtime.project_contexts.get(tmp_path, "beta")
    beta.ensure_notes_root()
    foreign = beta.story_store.create_entity(kind="character", name="异项目角色")
    local = alpha.create_entity(kind="character", name="示例人物")
    rule = alpha.create_entity(kind="world_rule", name="潮汐规则")
    chapter = alpha.create_chapter(
        title="第一章 灯塔",
        note_path="章节/第一章.md",
        contract={"goals": [{"id": "g1", "text": "找出熄灯原因"}]},
    )
    notes_root = runtime.project_contexts.get(tmp_path, "alpha").notes_root
    (notes_root / "设定").mkdir(parents=True, exist_ok=True)
    (notes_root / "设定" / "潮汐.md").write_text("潮汐设定。", encoding="utf-8")
    from backend.document_service import DocumentService
    DocumentService(alpha, notes_root).register_existing()
    monkeypatch.setattr(agent, "current_runtime", lambda: runtime)

    result = agent.get_agent_context_suggestions(project_id="alpha", q="", limit=50, kinds=None)
    by_source = {item["source_id"]: item for item in result["items"]}

    assert f"entity:{local['id']}" in by_source
    assert f"entity:{foreign['id']}" not in by_source
    document = next(item for item in result["items"] if item["kind"] == "document")
    assert document["source_id"].startswith("document:")
    assert document["detail"] == "设定/潮汐.md"
    assert f"chapter:{chapter['id']}" in by_source
    assert by_source["blueprint:book"]["alignment"] == "empty"
    assert by_source["blueprint:book"]["selectable"] is False
    assert by_source[f"blueprint:chapter:{chapter['id']}"]["alignment"] == "legacy"
    assert by_source[f"blueprint:chapter:{chapter['id']}"]["selectable"] is True
    assert len(result["items"]) <= 50

    filtered = agent.get_agent_context_suggestions(
        project_id="alpha", q="潮汐", limit=50, kinds="world_rule"
    )
    assert [item["source_id"] for item in filtered["items"]] == [f"entity:{rule['id']}"]


def test_context_suggestion_query_kind_and_page_limits_are_rejected(monkeypatch, tmp_path):
    from fastapi import HTTPException

    from backend.http.routers import agent

    runtime = _agent_test_runtime(tmp_path)
    monkeypatch.setattr(agent, "current_runtime", lambda: runtime)

    for kwargs in (
        {"q": "x" * 121},
        {"kinds": "arbitrary"},
        {"limit": 51},
    ):
        with pytest.raises(HTTPException) as error:
            agent.get_agent_context_suggestions(
                project_id="alpha", q=kwargs.get("q", ""), limit=kwargs.get("limit", 20),
                kinds=kwargs.get("kinds"),
            )
        assert error.value.status_code == 400


def test_blueprint_suggestions_expose_adopted_and_external_change_alignment(monkeypatch, tmp_path):
    from backend.http.routers import agent

    runtime = _agent_test_runtime(tmp_path)
    store = runtime.project_contexts.get(tmp_path, "alpha").story_store
    chapter = store.create_chapter(title="第一章 灯塔", note_path="章节/第一章.md")
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter['id']}"
    current = service.current(scope_key)
    draft = service.save_draft(
        scope_key=scope_key,
        content={"kind": "chapter", "title": "第一章 灯塔", "goals": [{"id": "g1", "text": "守住灯塔"}]},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id="op_chapter_blueprint_draft",
    )
    service.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_chapter_blueprint_adopt",
    )
    monkeypatch.setattr(agent, "current_runtime", lambda: runtime)

    adopted = agent.get_agent_context_suggestions(
        project_id="alpha", q="第一章", limit=10, kinds="blueprint"
    )["items"]
    adopted_row = next(row for row in adopted if row["source_id"] == f"blueprint:chapter:{chapter['id']}")
    assert adopted_row["alignment"] == "adopted"
    assert adopted_row["selectable"] is True
    assert adopted_row["requires_confirmation"] is False

    current_chapter = store.get_chapter(chapter["id"])
    contract = dict(current_chapter["contract"])
    contract["goals"] = [{"id": "g1", "text": "作者后来改了目标"}]
    store.update_chapter(chapter["id"], contract=contract)
    changed = agent.get_agent_context_suggestions(
        project_id="alpha", q="第一章", limit=10, kinds="blueprint"
    )["items"]
    changed_row = next(row for row in changed if row["source_id"] == f"blueprint:chapter:{chapter['id']}")

    assert changed_row["alignment"] == "external-change"
    assert changed_row["selectable"] is True
    assert changed_row["requires_confirmation"] is True


def test_main_reexports_agent_route_handlers_from_the_router():
    from backend import main
    from backend.http.routers import agent

    for name in (
        "get_agent_memory",
        "create_agent_session",
        "send_agent_message",
        "get_agent_context_suggestions",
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
