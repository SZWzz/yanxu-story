from fastapi.testclient import TestClient

from backend import agent as agent_module
from backend.ai import ModelResult
from backend import main


def _project(client: TestClient, project_id: str) -> None:
    response = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": f"项目 {project_id}"},
    )
    assert response.status_code == 200


def test_agent_session_is_project_scoped_and_draws_cards_as_a_tool(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-project"
    _project(client, project_id)

    note = client.post(
        f"/api/notes/第一章.md?project_id={project_id}",
        json={"content": "# 第一章\n\n灯塔在雨中熄灭。"},
    )
    assert note.status_code == 200
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={
            "note_path": "第一章.md",
            "title": "第一章",
            "content": "# 第一章\n\n灯塔在雨中熄灭。",
            "status": "drafting",
        },
    )
    assert chapter.status_code == 200
    chapter_id = chapter.json()["id"]

    session = client.post(
        "/api/agent/sessions",
        params={"project_id": project_id},
        json={"title": "第一章创作"},
    )
    assert session.status_code == 200
    session_id = session.json()["id"]

    message = client.post(
        f"/api/agent/sessions/{session_id}/messages",
        params={"project_id": project_id},
        json={
            "content": "给本章抽三张卡，增加压迫感",
            "intent": "draw_cards",
            "context": {"page": "editor", "chapter_id": chapter_id},
        },
    )
    assert message.status_code == 200
    payload = message.json()
    assert payload["project_id"] == project_id
    assert payload["assistant"]["role"] == "assistant"
    assert payload["assistant"]["content"]["type"] == "tool_result"
    assert payload["assistant"]["content"]["tool_name"] == "draw_cards"
    assert len(payload["assistant"]["content"]["result"]["cards"]) == 3
    assert payload["context_snapshot"]["chapter_id"] == chapter_id

    listed = client.get(
        f"/api/agent/sessions/{session_id}",
        params={"project_id": project_id},
    )
    assert listed.status_code == 200
    assert [item["role"] for item in listed.json()["messages"]] == ["user", "assistant"]
    assert listed.json()["tool_calls"][0]["tool_name"] == "draw_cards"

    other_project = "agent-other"
    _project(client, other_project)
    leaked = client.get(
        f"/api/agent/sessions/{session_id}",
        params={"project_id": other_project},
    )
    assert leaked.status_code == 404


def test_agent_context_tool_returns_sources_and_delivery_tool_is_deterministic(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-context"
    _project(client, project_id)
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    context_response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "看看当前故事上下文",
            "intent": "get_current_context",
            "context": {"page": "overview"},
        },
    )
    assert context_response.status_code == 200
    context_result = context_response.json()["assistant"]["content"]
    assert context_result["type"] == "tool_result"
    assert context_result["tool_name"] == "get_current_context"
    assert context_result["result"]["project_id"] == project_id
    assert "sources" in context_result["result"]

    delivery_response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "检查全书交付状态",
            "intent": "check_delivery",
            "context": {"page": "delivery"},
        },
    )
    assert delivery_response.status_code == 200
    delivery_result = delivery_response.json()["assistant"]["content"]
    assert delivery_result["tool_name"] == "check_delivery"
    assert delivery_result["result"]["status"] in {"ready", "blocked"}


def test_agent_can_stage_generation_and_promote_a_markdown_draft(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-authoring"
    _project(client, project_id)
    note_path = "草稿.md"
    note = client.post(
        f"/api/notes/{note_path}?project_id={project_id}",
        json={"content": "# 草稿\n\n还没有绑定章节。"},
    )
    assert note.status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={"note_path": "第一章.md", "title": "第一章", "content": "正文", "status": "drafting"},
    ).json()

    drawn = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "抽卡",
            "intent": "draw_cards",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    ).json()
    cards = drawn["assistant"]["content"]["result"]
    selected = next(card for card in cards["cards"] if card["status"] == "active")
    client.post(
        f"/api/story/card-sets/{cards['card_set']['id']}/select?project_id={project_id}",
        json={"card_id": selected["id"]},
    )
    generated = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "生成方向",
            "intent": "generate_direction",
            "arguments": {
                "chapter_id": chapter["id"],
                "card_set_id": cards["card_set"]["id"],
                "selected_card_id": selected["id"],
            },
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )
    assert generated.status_code == 200, generated.text
    generated_result = generated.json()["assistant"]["content"]
    assert generated_result["tool_name"] == "generate_direction"
    assert generated_result["result"]["run"]["status"] == "queued"

    promoted = client.post(
        f"/api/story/drafts/promote?project_id={project_id}",
        json={"note_path": note_path, "title": "草稿转章节"},
    )
    assert promoted.status_code == 200
    assert promoted.json()["title"] == "草稿转章节"
    assert promoted.json()["note_path"] == note_path


def test_agent_uses_recent_session_history_and_exposes_card_mutation_tools(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-history"
    _project(client, project_id)
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={"note_path": "第一章.md", "title": "第一章", "content": "正文", "status": "drafting"},
    ).json()
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    prompts = []

    class FakeProvider:
        def generate(self, request):
            prompts.append(request.prompt)
            return ModelResult(
                status="succeeded",
                text="已基于上下文回答。",
                output="已基于上下文回答。",
                provider="fake",
                model="test",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr(agent_module, "provider_for", lambda store: FakeProvider())
    first = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "先记住灯塔守望者是顾宁",
            "intent": "ask_agent",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )
    assert first.status_code == 200
    second = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "现在根据刚才的信息回答",
            "intent": "ask_agent",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )
    assert second.status_code == 200
    assert "先记住灯塔守望者是顾宁" in prompts[-1]

    drawn = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "抽卡",
            "intent": "draw_cards",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    ).json()["assistant"]["content"]["result"]
    card_set_id = drawn["card_set"]["id"]
    card_id = drawn["cards"][0]["id"]
    locked = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "锁定这张卡",
            "intent": "lock_card",
            "arguments": {"card_set_id": card_set_id, "card_id": card_id, "locked": True},
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )
    assert locked.status_code == 200
    locked_result = locked.json()["assistant"]["content"]
    assert locked_result["status"] == "succeeded"
    assert locked_result["result"]["locked"] is True


def test_agent_plan_workflow_starts_with_cards_and_returns_continuation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-workflow-plan"
    _project(client, project_id)
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={"note_path": "第一章.md", "title": "第一章", "content": "正文", "status": "drafting"},
    ).json()
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "开始本章创作",
            "intent": "plan_workflow",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )

    assert response.status_code == 200, response.text
    content = response.json()["assistant"]["content"]
    assert content["tool_name"] == "plan_workflow"
    result = content["result"]
    assert result["workflow"]["stage"] == "await_card_selection"
    assert "draw_cards" in result["workflow"]["tool_trace"]
    assert len(result["cards"]) == 3
    assert "generate_direction" in result["workflow"]["next_actions"]


def test_agent_run_facade_cancels_and_retries_the_same_run(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-run-controls"
    _project(client, project_id)
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={"note_path": "第一章.md", "title": "第一章", "content": "正文", "status": "drafting"},
    ).json()
    card_set = client.post(
        f"/api/story/card-sets?project_id={project_id}",
        json={"chapter_id": chapter["id"], "count": 3, "seed": 7},
    ).json()
    selected = next(item for item in card_set["cards"] if item["status"] == "active")
    client.post(
        f"/api/story/card-sets/{card_set['card_set']['id']}/select?project_id={project_id}",
        json={"card_id": selected["id"]},
    )
    run = client.post(
        f"/api/story/narrative-runs?project_id={project_id}",
        json={
            "chapter_id": chapter["id"],
            "kind": "direction",
            "card_set_id": card_set["card_set"]["id"],
            "selected_card_id": selected["id"],
        },
    ).json()

    canceled = client.post(
        f"/api/agent/runs/{run['id']}/cancel?project_id={project_id}",
    )
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["status"] == "canceled"

    retried = client.post(
        f"/api/agent/runs/{run['id']}/retry?project_id={project_id}",
        json={"idempotency_key": "agent-retry-run-controls"},
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["id"] == run["id"]
    assert retried.json()["status"] == "queued"


def test_agent_can_stage_draft_promotion_as_an_author_confirmed_tool(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-promote-tool"
    _project(client, project_id)
    note_path = "自由草稿.md"
    note = client.post(
        f"/api/notes/{note_path}?project_id={project_id}",
        json={"content": "草稿正文"},
    )
    assert note.status_code == 200
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "把这个草稿转成章节",
            "intent": "promote_draft_to_chapter",
            "arguments": {"note_path": note_path, "title": "自由草稿"},
            "context": {"page": "editor", "note_path": note_path},
        },
    )
    assert response.status_code == 200
    content = response.json()["assistant"]["content"]
    assert content["status"] == "succeeded"
    assert content["author_confirmation_required"] is True
    assert content["result"]["note_path"] == note_path
    assert content["result"]["preview"] is True
    assert not client.get(f"/api/story/chapters?project_id={project_id}").json()["chapters"]

    confirmed = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "确认转为章节",
            "intent": "promote_draft_to_chapter",
            "arguments": {"note_path": note_path, "title": "自由草稿", "confirm": True},
            "context": {"page": "editor", "note_path": note_path},
        },
    )
    assert confirmed.status_code == 200
    confirmed_content = confirmed.json()["assistant"]["content"]
    assert confirmed_content["author_confirmation_required"] is False
    assert confirmed_content["result"]["chapter"]["note_path"] == note_path


def test_agent_sessions_can_be_archived_without_leaking_project_scope(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-archive"
    _project(client, project_id)
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    archived = client.patch(
        f"/api/agent/sessions/{session['id']}",
        params={"project_id": project_id},
        json={"status": "archived"},
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    assert client.get("/api/agent/sessions", params={"project_id": project_id}).json()["sessions"] == []

    _project(client, "agent-archive-other")
    wrong_project = client.patch(
        f"/api/agent/sessions/{session['id']}",
        params={"project_id": "agent-archive-other"},
        json={"status": "active"},
    )
    assert wrong_project.status_code == 404
