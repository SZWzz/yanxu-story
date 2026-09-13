from __future__ import annotations

import time

from fastapi.testclient import TestClient

from backend import main


def test_runtime_api_returns_202_persists_events_and_is_idempotent(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    main._agent_runtime_workers.clear()
    main._agent_runtime_tasks.clear()
    client = TestClient(main.app)

    project_id = "runtime-api-project"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "运行时测试"}).status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    request = {
        "project_id": project_id,
        "content": "请读取当前故事上下文",
        "provider": "fake",
        "model": "story-test",
        "request_id": "runtime-api-request-1",
    }

    created = client.post(
        f"/api/agent/sessions/{session['id']}/runtime-runs",
        params={"project_id": project_id},
        json=request,
    )
    assert created.status_code == 202
    first = created.json()
    assert first["run_id"]
    assert first["project_id"] == project_id

    replay = client.post(
        f"/api/agent/sessions/{session['id']}/runtime-runs",
        params={"project_id": project_id},
        json=request,
    )
    assert replay.status_code == 202
    assert replay.json()["run_id"] == first["run_id"]

    terminal = None
    for _ in range(50):
        response = client.get(f"/api/agent/runtime-runs/{first['run_id']}", params={"project_id": project_id})
        assert response.status_code == 200
        terminal = response.json()
        if terminal["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
            break
        time.sleep(0.02)
    assert terminal is not None
    events = client.get(
        f"/api/agent/runtime-runs/{first['run_id']}/events",
        params={"project_id": project_id},
    )
    assert events.status_code == 200
    assert events.json()["events"][0]["type"] == "run_queued"
    assert all("raw_response" not in event["payload"] for event in events.json()["events"])

    session_after = client.get(f"/api/agent/sessions/{session['id']}", params={"project_id": project_id}).json()
    assert len([message for message in session_after["messages"] if message["role"] == "user"]) == 1


def test_runtime_request_persists_a_validated_author_selected_action(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "runtime-api-selected-action"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "Selected action"}).status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    created = client.post(
        f"/api/agent/sessions/{session['id']}/runtime-runs",
        params={"project_id": project_id},
        json={
            "project_id": project_id,
            "content": "查看人物",
            "intent": "get_story_entities",
            "arguments": {"kind": "character", "limit": 5},
            "provider": "fake",
            "model": "story-test",
            "request_id": "runtime-api-selected-action-1",
        },
    )

    assert created.status_code == 202
    run = client.get(
        f"/api/agent/runtime-runs/{created.json()['run_id']}",
        params={"project_id": project_id},
    ).json()
    assert run["context"]["requested_action"] == {
        "tool_name": "get_story_entities",
        "arguments": {"kind": "character", "limit": 5, "status": "active"},
    }


def test_runtime_api_keeps_project_scope_and_legacy_mode_is_unchanged(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "legacy")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "runtime-api-legacy"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "Legacy"}).status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    disabled = client.post(
        f"/api/agent/sessions/{session['id']}/runtime-runs",
        params={"project_id": project_id},
        json={"content": "不会启动新运行时"},
    )
    assert disabled.status_code == 409
    assert disabled.json()["detail"] == "agent_runtime_disabled"

    missing = client.get("/api/agent/runtime-runs/not-from-other-project", params={"project_id": "other"})
    assert missing.status_code == 404


def test_canon_proposal_api_requires_preview_then_explicit_apply(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "runtime-api-canon"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "Canon"}).status_code == 200

    preview = client.post(
        "/api/agent/canon-proposals/preview",
        params={"project_id": project_id},
        json={
            "kind": "entity_create",
            "payload": {"kind": "character", "name": "顾宁"},
            "idempotency_key": "canon-preview-1",
        },
    )
    assert preview.status_code == 200
    proposal = preview.json()
    assert proposal["status"] == "pending"

    no_key = client.post(
        f"/api/agent/canon-proposals/{proposal['id']}/apply",
        params={"project_id": project_id},
        json={},
    )
    assert no_key.status_code == 400

    applied = client.post(
        f"/api/agent/canon-proposals/{proposal['id']}/apply",
        params={"project_id": project_id},
        json={"idempotency_key": "canon-apply-1"},
    )
    assert applied.status_code == 200
    assert applied.json()["operation"]["status"] == "committed"
    assert client.get("/api/story/entities", params={"project_id": project_id}).json()["entities"][0]["name"] == "顾宁"


def test_runtime_proposal_alias_reject_endpoint_is_project_scoped(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "runtime-api-proposal-alias"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "Proposal alias"}).status_code == 200

    proposal = client.post(
        "/api/agent/canon-proposals/preview",
        params={"project_id": project_id},
        json={
            "kind": "entity_create",
            "payload": {"kind": "character", "name": "别名测试"},
            "idempotency_key": "proposal-alias-preview",
        },
    ).json()
    rejected = client.post(
        f"/api/agent/proposals/{proposal['id']}/reject",
        params={"project_id": project_id},
        json={"author_message": "不采用"},
    )

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"


def test_runtime_approval_endpoint_rejects_client_authority_overrides(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "runtime-api-approval-guard"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "Approval guard"}).status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
    from pydantic_ai.tools import DeferredToolRequests

    runtime = main.get_agent_runtime_store()
    created = runtime.create_logical_run(
        project_id=project_id,
        session_id=session["id"],
        prompt="确认写入",
        request_id="runtime-api-approval-guard-1",
    )
    requests = DeferredToolRequests(
        approvals=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="guard-write-1")]
    )
    runtime.complete_attempt(
        project_id=project_id,
        attempt_id=created["attempt"]["id"],
        status="completed",
        message_history=[ModelRequest(parts=[UserPromptPart("确认写入")])],
        deferred_requests=requests,
    )
    approval = runtime.create_approval_batch(
        project_id=project_id,
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        requests=requests,
    )[0]

    rejected = client.post(
        f"/api/agent/runtime-runs/{created['run']['id']}/approvals/{approval['id']}/approve",
        params={"project_id": project_id},
        json={"decision_version": approval["version"], "override_args": {"title": "伪造"}},
    )

    assert rejected.status_code == 400


def test_runtime_approval_replay_does_not_enqueue_resume_twice(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    enqueued: list[tuple[str, str]] = []
    monkeypatch.setattr(
        main,
        "enqueue_agent_runtime_attempt",
        lambda project_id, attempt_id: enqueued.append((project_id, attempt_id)),
    )
    client = TestClient(main.app)
    project_id = "runtime-api-approval-replay"
    assert client.post("/api/story/projects", json={"project_id": project_id, "name": "Approval replay"}).status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
    from pydantic_ai.tools import DeferredToolRequests

    runtime = main.get_agent_runtime_store()
    created = runtime.create_logical_run(
        project_id=project_id,
        session_id=session["id"],
        prompt="确认写入",
        request_id="runtime-api-approval-replay-1",
    )
    requests = DeferredToolRequests(
        approvals=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="replay-write-1")]
    )
    runtime.complete_attempt(
        project_id=project_id,
        attempt_id=created["attempt"]["id"],
        status="completed",
        message_history=[ModelRequest(parts=[UserPromptPart("确认写入")])],
        deferred_requests=requests,
    )
    approval = runtime.create_approval_batch(
        project_id=project_id,
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        requests=requests,
    )[0]
    payload = {"decision_version": approval["version"]}

    first = client.post(
        f"/api/agent/runtime-runs/{created['run']['id']}/approvals/{approval['id']}/approve",
        params={"project_id": project_id},
        json=payload,
    )
    replay = client.post(
        f"/api/agent/runtime-runs/{created['run']['id']}/approvals/{approval['id']}/approve",
        params={"project_id": project_id},
        json=payload,
    )

    assert first.status_code == replay.status_code == 200
    assert first.json()["resume_attempt_id"] == replay.json()["resume_attempt_id"]
    assert enqueued == [(project_id, first.json()["resume_attempt_id"])]


def test_runtime_supervisor_tracks_busy_projects_independently(monkeypatch) -> None:
    class _AliveThread:
        def is_alive(self):
            return True

    first = _AliveThread()
    monkeypatch.setattr(main, "_agent_runtime_threads", {first})
    monkeypatch.setattr(main, "_agent_runtime_thread_projects", {first: "project-a"})

    assert main._agent_runtime_project_busy("project-a") is True
    assert main._agent_runtime_project_busy("project-b") is False
