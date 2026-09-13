import json

from fastapi.testclient import TestClient

from backend import agent as agent_module
from backend.ai import ModelResult
from backend import main
from backend import story_job_worker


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
    assert payload["activity_trace"]
    assert payload["activity_trace"][0]["type"] == "thinking"
    assert any(item["type"] == "tool" and item["tool_name"] == "draw_cards" for item in payload["activity_trace"])
    assert payload["assistant"]["content"]["activity_trace"] == payload["activity_trace"]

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


def test_agent_reply_accepts_model_reasoning_and_attachments_without_persisting_secrets(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-composer-contract"
    _project(client, project_id)
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "读取当前故事线",
            "model": "deepseek-v4-flash",
            "reasoning_effort": "high",
            "attachments": [{"name": "参考.md", "type": "text/markdown", "text": "灯塔规则"}],
            "context": {"page": "editor"},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["request_profile"] == {"model": "deepseek-v4-flash", "reasoning_effort": "high"}
    assert payload["context_snapshot"]["attachments"][0]["name"] == "参考.md"
    assert payload["assistant"]["content"]["activity_trace"][-1]["type"] == "thinking"
    assert "api_key" not in json.dumps(payload, ensure_ascii=False).lower()

def test_draw_cards_uses_configured_provider_output(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-model-cards"
    _project(client, project_id)
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={
            "note_path": "第一章.md",
            "title": "第一章",
            "content": "灯塔在雨中熄灭，顾宁听见门外有脚步。",
            "status": "drafting",
        },
    ).json()
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    requests = []

    class FakeConfiguredProvider:
        name = "opencode-go"

        def generate(self, request):
            requests.append(request)
            output = {
                "cards": [
                    {
                        "type": "event",
                        "title": "模型生成的熄灯信号",
                        "premise": "模型根据本章正文提出一个不可逆的时间异常。",
                        "instruction": "让异常改变顾宁下一步的选择。",
                        "beats": ["异常出现", "顾宁回应", "留下新线索"],
                    },
                    {
                        "type": "conflict",
                        "title": "模型生成的门外条件",
                        "premise": "模型把门外脚步转化为必须回应的交换条件。",
                        "instruction": "让回应带来明确代价。",
                        "beats": ["条件提出", "选择被迫收窄", "代价落地"],
                    },
                    {
                        "type": "reveal",
                        "title": "模型生成的旧时刻",
                        "premise": "模型揭开熄灯事件与顾宁记忆之间的一层关系。",
                        "instruction": "只揭示一层，不直接解释全部真相。",
                        "beats": ["线索重现", "旧判断动摇", "真相留白"],
                    },
                ]
            }
            return ModelResult(
                status="succeeded",
                text=json.dumps(output, ensure_ascii=False),
                output=output,
                provider=self.name,
                model="deepseek-v4.1-flash",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr(agent_module, "provider_for", lambda store: FakeConfiguredProvider())
    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "根据正文和压迫感要求抽三张卡",
            "intent": "draw_cards",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )

    assert response.status_code == 200
    result = response.json()["assistant"]["content"]["result"]
    assert len(requests) == 1
    assert requests[0].output_mode == "json"
    assert "灯塔在雨中熄灭" in requests[0].prompt
    assert result["generation"]["source"] == "model"
    assert result["generation"]["provider"] == "opencode-go"
    assert result["generation"]["model"] == "deepseek-v4.1-flash"
    assert result["cards"][0]["title"] == "模型生成的熄灯信号"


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


def test_agent_search_project_uses_hybrid_graph_and_backlink_retrieval(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-hybrid-search"
    _project(client, project_id)
    for path, content in {
        "章节.md": "顾宁回到旧港。\n\n[[世界.md]]",
        "世界.md": "灯塔规则：潮汐改变时必须熄灯。",
    }.items():
        response = client.post(
            f"/api/notes/{path}?project_id={project_id}",
            json={"content": content},
        )
        assert response.status_code == 200

    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "搜索灯塔",
            "intent": "search_project",
            "context": {"page": "workspace"},
        },
    )
    assert response.status_code == 200
    result = response.json()["assistant"]["content"]["result"]
    assert result["retrieval"]["channels"] == ["lexical", "dense", "graph", "backlink"]
    assert any(
        item["path"] == "章节.md" and "backlink" in item["channels"]
        for item in result["results"]
    )


def test_agent_ask_agent_receives_project_canon_context(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-canon-context"
    _project(client, project_id)
    chapter = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={
            "note_path": "第一章.md",
            "title": "第一章",
            "content": "雾气从门缝涌入。",
            "status": "drafting",
        },
    ).json()
    for path, content in {
        "世界.md": "# 世界设定\n\n玄黄界的潮汐会改变航路。",
        "人物.md": "# 人物设定\n\n顾宁：灯塔守望者。",
        "关系.md": "# 关系与事实\n\n顾宁守护灯塔。",
        "故事线.md": "# 故事线\n\n灯塔的秘密仍未揭开。",
    }.items():
        response = client.post(
            f"/api/notes/{path}?project_id={project_id}",
            json={"content": content},
        )
        assert response.status_code == 200
    for payload in (
        {"kind": "character", "name": "顾宁", "summary": "灯塔守望者"},
        {"kind": "world", "name": "玄黄界", "summary": "潮汐改变航路"},
    ):
        assert client.post(f"/api/story/entities?project_id={project_id}", json=payload).status_code == 200

    requests = []

    class FakeAgentProvider:
        name = "fake-agent"

        def generate(self, request):
            requests.append(request)
            return ModelResult(
                status="succeeded",
                text="已读取项目正典。",
                output="已读取项目正典。",
                provider=self.name,
                model="fake-agent-model",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr(agent_module, "provider_for", lambda _store: FakeAgentProvider())
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "看看故事线、人物、关系和世界设定",
            "intent": "ask_agent",
            "context": {"page": "editor", "chapter_id": chapter["id"]},
        },
    )
    assert response.status_code == 200
    assert len(requests) == 1
    assert "[entity] 顾宁" in requests[0].prompt
    assert "[entity] 玄黄界" in requests[0].prompt
    assert "来源：世界.md" in requests[0].prompt
    assert "灯塔的秘密仍未揭开" in requests[0].prompt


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


def test_agent_plan_workflow_reports_missing_chapter_context(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-workflow-context-required"
    _project(client, project_id)
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "开始本章创作",
            "intent": "plan_workflow",
            "context": {"page": "editor", "chapter_id": ""},
        },
    )

    assert response.status_code == 200, response.text
    content = response.json()["assistant"]["content"]
    assert content["status"] == "failed"
    assert content["error"]["code"] == "chapter_context_required"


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
            "arguments": {"note_path": note_path, "title": "自由草稿", "confirm": "false"},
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


def test_agent_story_tools_cover_canon_reads_graph_and_reviewable_setting_writes(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-story-tools"
    _project(client, project_id)

    hero = client.post(
        f"/api/story/entities?project_id={project_id}",
        json={"kind": "character", "name": "顾宁", "summary": "守灯人"},
    ).json()
    rival = client.post(
        f"/api/story/entities?project_id={project_id}",
        json={"kind": "character", "name": "示例人物", "summary": "追踪者"},
    ).json()
    client.post(
        f"/api/story/relationships?project_id={project_id}",
        json={
            "source_entity_id": hero["id"],
            "target_entity_id": rival["id"],
            "relation_type": "rival",
        },
    )
    client.post(
        f"/api/story/facts?project_id={project_id}",
        json={
            "subject_entity_id": hero["id"],
            "predicate": "守护",
            "object_value": "灯塔",
        },
    )

    existing_thread = client.post(
        f"/api/story/threads?project_id={project_id}",
        json={"title": "旧线索", "summary": "等待作者推进", "entity_ids": [hero["id"]]},
    )
    assert existing_thread.status_code == 200

    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()

    entities = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={"content": "查看人物", "intent": "get_story_entities"},
    )
    assert entities.status_code == 200
    entity_result = entities.json()["assistant"]["content"]["result"]
    assert {item["name"] for item in entity_result["entities"]} == {"顾宁", "示例人物"}
    assert {item["id"] for item in entity_result["options"]} == {hero["id"], rival["id"]}

    relationships = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={"content": "查看关系", "intent": "get_story_relationships"},
    )
    assert relationships.status_code == 200
    assert len(relationships.json()["assistant"]["content"]["result"]["relationships"]) == 1

    facts = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={"content": "查看事实", "intent": "get_story_facts"},
    )
    assert facts.status_code == 200
    assert facts.json()["assistant"]["content"]["result"]["facts"][0]["predicate"] == "守护"

    threads = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={"content": "查看故事线", "intent": "get_story_threads"},
    )
    assert threads.status_code == 200
    assert any(
        item["title"] == "旧线索"
        for item in threads.json()["assistant"]["content"]["result"]["threads"]
    )

    graph = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={"content": "查看图谱", "intent": "get_graph_context"},
    )
    assert graph.status_code == 200
    assert graph.json()["assistant"]["content"]["result"]["graph"]["project_id"] == project_id

    class FakeSettingProvider:
        name = "fake-setting"

        def generate(self, request):
            output = {
                "candidates": [
                    {
                        "kind": "entity",
                        "payload": {"kind": "world", "name": "雾港", "summary": "潮雾中的港城"},
                        "risks": [],
                    },
                    {
                        "kind": "relationship",
                        "payload": {
                            "source_entity_id": hero["id"],
                            "target_name": "雾港",
                            "relation_type": "hostile_to",
                            "notes": "顾宁无法进入雾港",
                        },
                        "risks": [{"code": "unconfirmed", "severity": "warning"}],
                    },
                    {
                        "kind": "entity",
                        "payload": {"kind": "character", "name": "林澈", "summary": "雾港的引路人"},
                        "risks": [],
                    },
                    {
                        "kind": "fact",
                        "payload": {
                            "subject_entity_id": hero["id"],
                            "predicate": "守护",
                            "object_value": "灯塔",
                        },
                        "risks": [],
                    },
                    {
                        "kind": "relationship",
                        "payload": {
                            "source_entity_id": hero["id"],
                            "target_name": "雾港",
                            "relation_type": "allied_with",
                            "notes": "顾宁与雾港暂时合作",
                        },
                        "risks": [],
                    },
                    {
                        "kind": "thread",
                        "payload": {
                            "title": "灯塔的秘密",
                            "summary": "顾宁必须查明灯塔熄灭原因",
                            "status": "open",
                            "entity_ids": [hero["id"]],
                        },
                        "risks": [],
                    },
                ]
            }
            return ModelResult(
                status="succeeded",
                text=json.dumps(output, ensure_ascii=False),
                output=output,
                provider=self.name,
                model="setting-model",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store: FakeSettingProvider())
    generated = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "生成一个世界观和一条关系候选",
            "intent": "generate_setting_candidates",
            "arguments": {"instruction": "补充雾港设定"},
        },
    )
    assert generated.status_code == 200
    generated_result = generated.json()["assistant"]["content"]["result"]
    assert generated_result["run"]["kind"] == "setting"
    assert [item["status"] for item in generated_result["candidates"]] == ["staged"] * 6
    assert {item["name"] for item in client.get(f"/api/story/entities?project_id={project_id}").json()["entities"]} == {"顾宁", "示例人物"}

    entity_candidate = next(item for item in generated_result["candidates"] if item["kind"] == "entity")
    preview = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "预览应用世界观候选",
            "intent": "apply_setting_candidate",
            "arguments": {"candidate_id": entity_candidate["id"]},
        },
    )
    assert preview.status_code == 200
    preview_result = preview.json()["assistant"]["content"]["result"]
    assert preview_result["preview"] is True
    assert preview_result["author_confirmation_required"] is True

    applied = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "确认应用世界观候选",
            "intent": "apply_setting_candidate",
            "arguments": {
                "candidate_id": entity_candidate["id"],
                "confirm": True,
                "author_message": "作者确认雾港",
            },
        },
    )
    assert applied.status_code == 200
    assert applied.json()["assistant"]["content"]["result"]["entity"]["name"] == "雾港"
    world_document = client.get(
        f"/api/notes/世界.md?project_id={project_id}"
    )
    assert world_document.status_code == 200
    assert "雾港" in world_document.json()["content"]

    person_candidate = next(
        item for item in generated_result["candidates"]
        if item["kind"] == "entity" and item["payload"].get("name") == "林澈"
    )
    applied_person = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "确认应用人物候选",
            "intent": "apply_setting_candidate",
            "arguments": {"candidate_id": person_candidate["id"], "confirm": True},
        },
    )
    assert applied_person.status_code == 200
    person_document = client.get(f"/api/notes/人物.md?project_id={project_id}")
    assert person_document.status_code == 200
    assert "林澈" in person_document.json()["content"]

    fact_candidate = next(item for item in generated_result["candidates"] if item["kind"] == "fact")
    applied_fact = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "确认应用事实候选",
            "intent": "apply_setting_candidate",
            "arguments": {"candidate_id": fact_candidate["id"], "confirm": True},
        },
    )
    assert applied_fact.status_code == 200
    fact_document = client.get(f"/api/notes/关系.md?project_id={project_id}")
    assert fact_document.status_code == 200
    assert "守护" in fact_document.json()["content"]

    applied_relationship_candidate = next(
        item for item in generated_result["candidates"]
        if item["kind"] == "relationship" and item["payload"].get("relation_type") == "allied_with"
    )
    applied_relationship = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "确认应用关系候选",
            "intent": "apply_setting_candidate",
            "arguments": {"candidate_id": applied_relationship_candidate["id"], "confirm": True},
        },
    )
    assert applied_relationship.status_code == 200
    relationship_document = client.get(f"/api/notes/关系.md?project_id={project_id}")
    assert "雾港" in relationship_document.json()["content"]

    thread_candidate = next(item for item in generated_result["candidates"] if item["kind"] == "thread")
    applied_thread = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "确认应用故事线候选",
            "intent": "apply_setting_candidate",
            "arguments": {
                "candidate_id": thread_candidate["id"],
                "confirm": True,
                "author_message": "作者确认灯塔故事线",
            },
        },
    )
    assert applied_thread.status_code == 200
    assert applied_thread.json()["assistant"]["content"]["result"]["thread"]["title"] == "灯塔的秘密"
    storyline_document = client.get(
        f"/api/notes/故事线.md?project_id={project_id}"
    )
    assert storyline_document.status_code == 200
    assert "灯塔的秘密" in storyline_document.json()["content"]

    relationship_candidate = next(item for item in generated_result["candidates"] if item["kind"] == "relationship")
    rejected = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "拒绝这条关系候选",
            "intent": "reject_setting_candidate",
            "arguments": {"candidate_id": relationship_candidate["id"]},
        },
    )
    assert rejected.status_code == 200
    assert rejected.json()["assistant"]["content"]["result"]["candidate"]["status"] == "rejected"

    other_project = "agent-story-tools-other"
    _project(client, other_project)
    leaked = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": other_project},
        json={"content": "读取人物", "intent": "get_story_entities"},
    )
    assert leaked.status_code == 404


def test_agent_infers_canon_read_intents_from_common_story_phrases():
    assert agent_module.AgentService.infer_intent("查看人物关系") == "get_story_relationships"
    assert agent_module.AgentService.infer_intent("查看世界观") == "get_story_entities"
    assert agent_module.AgentService.infer_intent("查看事实") == "get_story_facts"
    assert agent_module.AgentService.infer_intent("查看故事线") == "get_story_threads"


def test_agent_setting_generation_failure_exposes_retry_instead_of_apply(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "agent-setting-failure"
    _project(client, project_id)

    class InvalidSettingProvider:
        name = "invalid-setting"

        def generate(self, request):
            output = {"candidates": []}
            return ModelResult(
                status="succeeded",
                text=json.dumps(output),
                output=output,
                provider=self.name,
                model="setting-model",
                project_id=request.project_id,
                input_fingerprint=request.input_fingerprint,
            )

    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store: InvalidSettingProvider())
    session = client.post("/api/agent/sessions", params={"project_id": project_id}, json={}).json()
    response = client.post(
        f"/api/agent/sessions/{session['id']}/messages",
        params={"project_id": project_id},
        json={
            "content": "生成设定候选",
            "intent": "generate_setting_candidates",
        },
    )
    assert response.status_code == 200
    content = response.json()["assistant"]["content"]
    assert content["status"] == "succeeded"
    assert content["result"]["run"]["status"] == "failed"
    assert content["result"]["next_actions"] == ["get_task_status", "retry"]
