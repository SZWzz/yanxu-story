"""Project-scoped notification inbox: durable read state and source sync."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend import story_blueprint_repository as blueprint_repo
from backend.agent_store import AgentStore
from backend.notifications import NotificationService
from backend.story_state import StoryStateStore


@pytest.fixture
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    registry = ProjectContextRegistry(default_project_id=main._story_project_id)
    monkeypatch.setattr(main, "_project_contexts", registry)
    monkeypatch.setattr(main.app.state.runtime, "project_contexts", registry)
    with TestClient(main.app) as test_client:
        yield test_client


def _project(client, project_id: str = "alpha") -> None:
    response = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": project_id.title()},
    )
    assert response.status_code == 200, response.text


def _proposal(store: StoryStateStore, kind: str = "fact") -> dict:
    return store.create_proposal(
        kind=kind,
        payload={"name": "顾宁", "value": "井台"},
        source_revision="rev-1",
    )


def test_pending_proposal_becomes_a_readable_dismissible_notification(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    proposal = _proposal(store)
    service = NotificationService(store)

    listed = service.list()
    assert listed["unread_count"] == 1
    assert listed["has_more"] is False
    row = listed["notifications"][0]
    assert row["kind"] == "proposal_pending"
    assert row["title"] == "设定提案等待审阅"
    assert row["body"] == "查看「故事事实」提案，再决定是否采用。"
    assert row["target"]["proposalKind"] == "canon"
    assert row["read"] is False
    assert row["target"]["section"] == "version"
    assert row["target"]["proposalId"] == proposal["id"]

    # Re-syncing the same durable proposal is idempotent.
    assert service.list()["notifications"][0]["id"] == row["id"]
    assert service.list()["unread_count"] == 1

    read = service.mark_read(row["id"])
    assert read["read"] is True
    assert service.list()["unread_count"] == 0

    dismissed = service.dismiss(row["id"])
    assert dismissed["dismissed"] is True
    assert service.list()["notifications"] == []

    # The source is still pending, but a dismissed row must not come back.
    assert service.list()["notifications"] == []
    assert store.get_proposal(proposal["id"])["status"] == "pending"


def test_proposal_notifications_explain_the_change_without_showing_internal_names(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    cases = {
        "relationship": "查看「关系设定」提案，再决定是否采用。",
        "thread_update": "查看「修改故事线」提案，再决定是否采用。",
        "entity_delete": "查看「删除设定」提案，再决定是否采用。",
        "unknown_extension_type": "查看这份设定提案，再决定是否采用。",
    }
    expected = {_proposal(store, kind)["id"]: body for kind, body in cases.items()}
    rows = NotificationService(store).list()["notifications"]
    assert {row["target"]["proposalId"]: row["body"] for row in rows} == expected


def test_resolved_proposal_clears_unread_without_deleting_history(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    proposal = _proposal(store)
    service = NotificationService(store)
    row = service.list()["notifications"][0]

    store.set_proposal_status(proposal["id"], "rejected")
    listed = service.list()
    assert listed["unread_count"] == 0
    assert listed["notifications"][0]["id"] == row["id"]
    assert listed["notifications"][0]["read"] is True


@pytest.mark.parametrize(
    ("scope", "label"), [("book", "全书蓝图"), ("chapter:missing-chapter-id", "章节蓝图")]
)
def test_pending_blueprint_draft_notifies_and_resolves_when_rejected(tmp_path, scope, label):
    store = StoryStateStore(tmp_path, project_id="alpha")
    blueprint_repo.insert_draft(
        store,
        draft_id="blueprint-draft-1",
        scope_key=scope,
        revision=1,
        origin="ai",
        status="proposed",
        content={},
        content_hash="hash-1",
        base_content_hash="",
        base_adopted_revision_id=None,
        base_book_revision_id=None,
    )
    service = NotificationService(store)
    listed = service.list()
    assert listed["unread_count"] == 1
    row = listed["notifications"][0]
    assert row["kind"] == "proposal_pending"
    assert row["title"] == "蓝图提案等待审阅"
    assert row["body"] == f"查看「{label}」的新提案，再决定采用或驳回。"
    assert row["target"]["proposalKind"] == "blueprint"
    assert row["target"]["proposalId"] == "blueprint-draft-1"

    assert blueprint_repo.update_draft(
        store, "blueprint-draft-1", expected_revision=1, status="rejected"
    )
    resolved = service.list()
    assert resolved["unread_count"] == 0
    assert resolved["notifications"][0]["read"] is True


def test_waiting_for_a_child_needs_no_author_reply_or_notification(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)
    session = agent.create_session(title="核查线索")
    turn = agent.create_turn(session["id"], request_id="check", prompt="核对小榛的铜钥匙")
    inbox = NotificationService(store)
    child = {"kind": "child_wait", "tool_call_id": "read", "status": "pending"}
    question = {"kind": "question", "tool_call_id": "ask", "status": "pending"}

    def attention():
        return agent.list_sessions(limit=10)["sessions"][0]["attention"]

    agent.update_turn(turn["id"], status="waiting_user", pending_interaction={"kind": "child_wait", "items": [child]})
    assert attention() == "running"
    assert inbox.list()["notifications"] == []
    agent.update_turn(turn["id"], pending_interaction={"kind": "child_wait", "items": [child, question]})
    assert attention() == "waiting"
    assert inbox.list()["unread_count"] == 1
    agent.update_turn(turn["id"], pending_interaction={"kind": "question", "items": [child, {**question, "status": "resolved"}]})
    assert attention() == "running"
    assert inbox.list()["unread_count"] == 0
    assert agent.get_turn(turn["id"])["status"] == "waiting_user"


def test_agent_turn_attention_and_completion_notifications_are_durable(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)
    session = agent.create_session(title="第三章审阅")
    turn = agent.create_turn(session["id"], request_id="req-1", prompt="检查第三章")
    service = NotificationService(store)

    # First sync establishes the success baseline and creates no historical noise.
    assert service.list()["notifications"] == []

    agent.update_turn(turn["id"], status="waiting_user")
    waiting = service.list()
    assert waiting["unread_count"] == 1
    waiting_row = waiting["notifications"][0]
    assert waiting_row["kind"] == "task_attention"
    assert waiting_row["title"] == "助手在等你回复"
    assert waiting_row["body"] == "打开「第三章审阅」，回答问题或确认下一步操作。"
    assert waiting_row["target"] == {
        "section": "task",
        "taskId": session["id"],
        "turnId": turn["id"],
    }

    agent.update_turn(turn["id"], status="succeeded")
    completed = service.list()
    assert completed["unread_count"] == 1
    completed_row = completed["notifications"][0]
    assert completed_row["kind"] == "task_completed"
    assert completed_row["title"] == "任务已完成"
    assert completed_row["body"] == "打开「第三章审阅」查看结果。"
    assert completed_row["read"] is False
    # The old waiting notification stays as history but is no longer unread.
    assert any(
        row["id"] == waiting_row["id"] and row["read"] is True
        for row in completed["notifications"]
    )

    # A later sync must not mark the newly completed notification read.
    again = service.list()
    assert again["unread_count"] == 1
    assert again["notifications"][0]["id"] == completed_row["id"]
    assert again["notifications"][0]["read"] is False


def test_failed_turn_notification_names_the_error_and_clears_when_retried(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)
    session = agent.create_session(title="第四章校对")
    turn = agent.create_turn(session["id"], request_id="req-fail", prompt="校对第四章")
    service = NotificationService(store)
    service.list()

    agent.update_turn(
        turn["id"],
        status="failed",
        error_code="provider_timeout",
        error_message="模型连接超时",
    )
    failed = service.list()
    assert failed["unread_count"] == 1
    row = failed["notifications"][0]
    assert row["kind"] == "task_attention"
    assert row["title"] == "任务未能完成"
    assert "模型连接超时" in row["body"]
    assert row["tone"] == "error"

    agent.update_turn(turn["id"], status="queued")
    retried = service.list()
    assert retried["unread_count"] == 0
    assert retried["notifications"][0]["read"] is True


def test_task_notifications_distinguish_an_unknown_result_from_a_failure(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent = AgentStore(store)
    for status, code, detail in (
        ("outcome_unknown", "outcome_unknown", ""),
        ("failed", "provider_unavailable", "ProviderUnavailable: upstream error"),
        ("failed", "invalid_model_output", ""),
        ("failed", "unknown_error_code", "internal-only debug details"),
    ):
        session = agent.create_session(title="第一章改稿")
        turn = agent.create_turn(session["id"], request_id=code, prompt="改稿")
        agent.update_turn(turn["id"], status="running")
        agent.update_turn(turn["id"], status=status, error_code=code, error_message=detail)

    rows = NotificationService(store).list()["notifications"]
    assert len(rows) == 4
    assert {row["body"] for row in rows} == {
        "「第一章改稿」的结果还不确定。请先核对对话和作品，再决定是否重试。",
        "「第一章改稿」中断了。模型服务暂不可用，请检查连接和模型设置。",
        "「第一章改稿」中断了。模型的回复格式不符合要求，请在对话中查看详情。",
        "打开「第一章改稿」查看失败原因和已完成的步骤。",
    }


def test_notification_inbox_is_project_scoped_and_paginates(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    for index in range(3):
        _proposal(alpha, kind=f"fact-{index}")
    _proposal(beta, kind="beta-only")

    alpha_service = NotificationService(alpha)
    first = alpha_service.list(limit=2)
    assert len(first["notifications"]) == 2
    assert first["has_more"] is True
    assert first["next_cursor"]
    second = alpha_service.list(limit=2, cursor=first["next_cursor"])
    assert len(second["notifications"]) == 1
    assert second["has_more"] is False
    assert {row["id"] for row in first["notifications"]} | {
        row["id"] for row in second["notifications"]
    } == {row["id"] for row in alpha_service.list(limit=100)["notifications"]}

    beta_rows = NotificationService(beta).list()
    assert beta_rows["unread_count"] == 1
    alpha_ids = {row["id"] for row in alpha_service.list(limit=100)["notifications"]}
    assert beta_rows["notifications"][0]["id"] not in alpha_ids
    assert beta_rows["notifications"][0]["target"]["proposalId"] != first["notifications"][0]["target"]["proposalId"]


def test_notification_http_contract_and_errors(client, tmp_path):
    _project(client)
    store = StoryStateStore(tmp_path, project_id="alpha")
    proposal = _proposal(store)

    listed = client.get("/api/projects/alpha/notifications")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["unread_count"] == 1
    notification = body["notifications"][0]
    assert notification["target"]["proposalId"] == proposal["id"]

    read = client.post(f"/api/projects/alpha/notifications/{notification['id']}/read")
    assert read.status_code == 200, read.text
    assert read.json()["read"] is True
    assert client.get("/api/projects/alpha/notifications").json()["unread_count"] == 0

    _project(client, "beta")
    beta = client.get("/api/projects/beta/notifications")
    assert beta.status_code == 200
    assert beta.json()["notifications"] == []
    assert beta.json()["unread_count"] == 0

    missing = client.post("/api/projects/alpha/notifications/not-there/read")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "notification_not_found"

    dismissed = client.delete(f"/api/projects/alpha/notifications/{notification['id']}")
    assert dismissed.status_code == 200
    assert client.get("/api/projects/alpha/notifications").json()["notifications"] == []

    ghost = client.get("/api/projects/ghost/notifications")
    assert ghost.status_code == 404


def test_notification_sync_watermark_is_per_project_and_survives_deleted_task(tmp_path):
    from backend.notifications import NotificationService

    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="Alpha")
    catalog.create_project(project_id="beta", name="Beta")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    alpha_agent = AgentStore(alpha)
    alpha_session = alpha_agent.create_session(title="Alpha task")
    alpha_turn = alpha_agent.create_turn(alpha_session["id"], request_id="r-a", prompt="a")
    alpha_agent.update_turn(alpha_turn["id"], status="waiting_user")
    assert NotificationService(alpha).list()["unread_count"] == 1

    beta_agent = AgentStore(beta)
    beta_session = beta_agent.create_session(title="Beta task")
    beta_turn = beta_agent.create_turn(beta_session["id"], request_id="r-b", prompt="b")
    beta_agent.update_turn(beta_turn["id"], status="waiting_user")
    beta_agent.update_turn(beta_turn["id"], status="succeeded")
    first = NotificationService(beta).list()
    assert any(item["kind"] == "task_completed" for item in first["notifications"])
    # The waiting turn must be terminal before a session can be archived.
    # Deleting an archived session removes its source but must retire unread stale guidance.
    with alpha._agent_connect() as connection:
        updated_at_value = str(connection.execute(
            "SELECT updated_at FROM agent_v2_sessions WHERE id = ?", (alpha_session["id"],)
        ).fetchone()[0])
    # Mark terminal but do NOT sync alpha: the old attention row is still unread.
    with alpha._agent_connect() as connection:
        connection.execute(
            "UPDATE agent_v2_turns SET status = 'succeeded' WHERE id = ?", (alpha_turn["id"],)
        )
        connection.commit()
    archived = alpha_agent.update_session_metadata(
        alpha_session["id"], archived=True, expected_updated_at=updated_at_value,
    )
    alpha_agent.delete_session(alpha_session["id"], expected_updated_at=archived["updated_at"])
    stale = NotificationService(alpha).list()
    assert stale["unread_count"] == 0
    assert all(item["read"] for item in stale["notifications"])
