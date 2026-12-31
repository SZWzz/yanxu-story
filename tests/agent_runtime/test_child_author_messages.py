"""Author questions continue a child without submitting another parent turn."""

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent_child_policy import CHILD_PROFILE_READONLY, CHILD_PROFILE_STAGED
from backend.agent_child_scope import build_scope_fact
from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import AssistantMessage, StopReason, ThinkingContent, ToolCall, UserMessage
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.http.routers import agent
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_child_step_b_lifecycle import _archive_messages, _assistant_text, _seed_turn
from tests.core_script import CoreScript


@pytest.fixture
def conversation(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    stores = {pid: StoryStateStore(tmp_path / "vault", project_id=pid) for pid in ("alpha", "beta")}
    story = stores["alpha"]
    viewer = story.create_entity(kind="character", name="关歌")["id"]
    fact = story.create_fact(subject_entity_id=viewer, predicate="记录", object_value="昨夜无人来访")["id"]
    story.record_cognition(viewer, record_type="fact", record_id=fact, stance="knows", content="昨夜无人来访")
    script = CoreScript(output_text=f"关歌还不知道陈灯来过。依据 {fact}")
    service = AgentService(stores.__getitem__, lambda _: notes, stream_fn_factory=lambda **kw: script)
    journal = AgentStore(stores["alpha"])
    session, turn, attempt = _seed_turn(journal)
    tid = turn["id"]
    journal.update_turn(tid, status="succeeded", assistant_text="主会话已完成")
    journal.register_child_run(
        child_run_id="original", parent_turn_id=tid, parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"], parent_task_id=tid, spawn_identity="original-spawn",
        call_id="original-call", instruction="检查人物认知", profile=CHILD_PROFILE_STAGED,
        tools=["read_chapter", "stage_entity_change"], budget_reserved=5,
        scope_fact=build_scope_fact({"scope": "pov", "viewer_entity_id": viewer}),
        material_refs=[fact],
        options={"role": "审校员", "execution_mode": "background"},
    )
    child_attempt = journal.claim_child_attempt("original", worker_id="seed")["attempt"]
    _archive_messages(
        journal, "original", child_attempt["attempt_id"], "seed", child_attempt["lease_token"],
        [UserMessage(content="检查人物认知"), _assistant_text("陈灯已离开灯塔。")],
    )
    journal.complete_child_attempt(
        child_attempt["attempt_id"], worker_id="seed", lease_token=child_attempt["lease_token"],
        status="succeeded", result={"findings": "陈灯已离开灯塔。", "sources": []},
    )
    journal.settle_child_grant("original", state="settled", actual=0)
    # A question days later gets a new child deadline, even with a parent deadline configured.
    service.agent_run_deadline_seconds = 120
    with journal._connect() as db:
        db.execute("UPDATE agent_v2_attempts SET created_at = '2020-01-01T12:00:00+00:00' WHERE id = ?",
                   (attempt["id"],))
    monkeypatch.setattr(agent, "get_story_agent_service", lambda: service)
    app = FastAPI()
    app.include_router(agent.api_router, prefix="/api")
    base = f"/api/agent/sessions/{session['id']}/turns/{tid}/child-runs"
    with TestClient(app) as client:
        client.params = {"project_id": "alpha"}
        yield client, base, journal, session, turn, service, script
        client.portal.call(service._await_child_drivers)
        client.portal.call(service._close_budget_ledgers)


def test_author_follow_up_is_a_readonly_continuation_not_a_parent_turn(conversation):
    client, base, journal, session, turn, service, script = conversation
    url = f"{base}/original/messages"
    body = {"request_id": "question-1", "message": "关歌知道吗？"}
    before = journal.get_child_run("original")
    accepted = client.post(url, json=body)
    assert accepted.status_code == 200, accepted.text
    child = accepted.json()["child"]
    cid = child["child_run_id"]
    assert cid != "original"
    assert child["continued_from_child_run_id"] == "original"
    assert child["instruction"] == body["message"]
    assert child["author_followup"] is True
    assert child["role"] == "审校员"
    assert child["profile"] == CHILD_PROFILE_READONLY
    assert child["tools"] == ["read_chapter"]
    assert not {"scope_fact", "options", "call_id", "parent_attempt_id"} & child.keys()
    client.portal.call(service._await_child_drivers)
    detail = client.get(f"{base}/{cid}/transcript")
    assert detail.status_code == 200, detail.text
    done = detail.json()["child"]
    assert done["status"] == "succeeded", detail.text
    assert done["result"]["findings"] == script.output_text
    row = journal.get_child_run(cid)
    assert row["scope_fingerprint"] == before["scope_fingerprint"]
    assert datetime.fromisoformat(row["deadline_at"]) > datetime.now(timezone.utc)
    assert journal.get_child_run("original") == before
    assert "陈灯已离开灯塔。" in str(script.calls[0].messages)
    assert body["message"] in str(script.calls[0].messages)
    assert client.post(url, json=body).json()["child"] == done
    assert client.post(url, json={**body, "message": "不同的问题"}).status_code == 409
    assert len(journal.list_child_runs(turn["id"])) == 2
    assert len(script.calls) == 1
    parent, = journal.list_turns(session["id"])
    assert parent["id"] == turn["id"] and parent["assistant_text"] == "主会话已完成"
    event, = journal.list_events(session["id"], public=True)
    assert event["type"] == "child_result"
    assert event["payload"]["child_run_id"] == cid and event["payload"]["child_status"] == "succeeded"

    async def balance():
        ledger = await service._budget_ledger("alpha")
        return await ledger.balance(root_task_id=turn["id"], limit=service.agent_root_request_limit)

    usage = client.portal.call(balance)
    assert usage["used"] == 1 and usage["reserved"] == 0


def test_author_question_checks_identity_state_and_payload(conversation):
    client, base, journal, session, turn, service, script = conversation
    url = f"{base}/original/messages"
    body = {"request_id": "question-2", "message": "复核上一轮。"}
    for invalid in ({"provider": "injected"}, {"message": " "}, {"message": "问" * 4001}, {"request_id": " "}):
        response = client.post(url, json={**body, **invalid})
        assert response.status_code == 400
        assert response.json()["detail"] == "无法识别这次操作，请检查填写的内容后重试。"
    for target in (url.replace(session["id"], "other"), url.replace(turn["id"], "other"), url.replace("original", "other")):
        assert client.post(target, json=body).status_code == 404
    assert client.post(url, json=body, params={"project_id": "beta"}).status_code == 404
    for status in ("cancelled", "outcome_unknown"):
        journal.update_child_run("original", status=status)
        denied = client.post(url, json=body)
        assert denied.status_code == 409
        assert denied.json()["detail"] == "只有任务已完成或已失败时，才能向协作助手追问。"
    missing = client.post(f"{base}/missing/cancel")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "找不到这项协作任务。"
    assert len(journal.list_child_runs(turn["id"])) == 1 and not script.calls


def test_second_question_replays_the_first_exchange_and_the_original_task(conversation):
    client, base, journal, session, _, service, script = conversation
    first = client.post(f"{base}/original/messages", json={"request_id": "q1", "message": "关歌知道吗？"})
    assert first.status_code == 200, first.text
    client.portal.call(service._await_child_drivers)
    first_id = first.json()["child"]["child_run_id"]
    first_answer = script.output_text
    script.output_text = "她的记录里没有访客。"
    next_body = {"request_id": "q2", "message": "她写了什么？"}
    second = client.post(f"{base}/{first_id}/messages", json=next_body)
    assert second.status_code == 200, second.text
    client.portal.call(service._await_child_drivers)
    latest = client.post(f"{base}/{first_id}/messages", json=next_body).json()["child"]
    assert latest["continued_from_child_run_id"] == first_id
    assert latest["result"]["findings"] == script.output_text
    assert len(script.calls) == 2
    sent = str(script.calls[1].messages)
    for text in ("检查人物认知", "陈灯已离开灯塔。", "关歌知道吗？", first_answer, next_body["message"]):
        assert text in sent
    assert client.post(f"{base}/original/messages", json=next_body).status_code == 409
    assert len(journal.list_events(session["id"])) == 2
    assert len(journal.list_turns(session["id"])) == 1


def test_each_question_projects_only_its_own_thinking_and_tools_while_preserving_replay(conversation, monkeypatch):
    client, base, journal, _, _, service, script = conversation
    next_message = script._next_message

    def answer(context):
        if len(script.calls) == 1:
            return AssistantMessage(
                content=[ThinkingContent(thinking="第一问的过程"), ToolCall(id="first-read", name="read_chapter", arguments={})],
                stop_reason=StopReason.TOOL_USE,
            )
        return next_message(context)

    monkeypatch.setattr(script, "_next_message", answer)

    def ask(target, request_id, question):
        reply = client.post(f"{base}/{target}/messages", json={"request_id": request_id, "message": question})
        assert reply.status_code == 200, reply.text
        client.portal.call(service._await_child_drivers)
        return reply.json()["child"]["child_run_id"]

    first = ask("original", "first", "她当晚的记录是什么？")
    first_answer = script.output_text
    script.output_text = "第二问只回答正文。"
    second = ask(first, "second", "她有见到陈灯吗？")
    before = journal.list_child_transcript_entries(second)
    assert first_answer in str(script.calls[-1].messages)
    assert first_answer in str(before["messages"])
    detail = client.get(f"{base}/{second}/transcript").json()
    assert detail["thinking_count"] == detail["tool_call_count"] == 0, detail["steps"]
    assert [step["kind"] for step in detail["steps"]] == ["task", "assistant"]
    assert "她有见到陈灯吗？" in detail["steps"][0]["summary"]
    assert detail["steps"][1]["summary"] == script.output_text
    assert journal.list_child_transcript_entries(second) == before
    original_detail = client.get(f"{base}/{first}/transcript").json()
    assert original_detail["thinking_count"] == original_detail["tool_call_count"] == 1
    assert [step["kind"] for step in original_detail["steps"]] == [
        "task", "thinking", "tool_call", "tool_result", "assistant",
    ]
    assert original_detail["steps"][1]["summary"] == "第一问的过程"
    assert "她当晚的记录是什么？" in original_detail["steps"][0]["summary"]
    limited = client.get(f"{base}/{first}/transcript", params={"limit": 2}).json()
    assert limited["steps"] == original_detail["steps"][:2]


def test_standalone_router_denies_unlicensed_author_questions(conversation, monkeypatch):
    from backend import licensing_gate

    client, base, journal, _, turn, _, script = conversation
    monkeypatch.setattr(licensing_gate, "capability_denied", lambda feature: feature == "agent.child_runs")
    monkeypatch.setattr(licensing_gate, "denial_detail", lambda feature: {"capability": feature})
    denied = client.post(f"{base}/original/messages", json={"request_id": "deny", "message": "她知道吗？"})
    assert denied.status_code == 403
    assert denied.json()["detail"]["capability"] == "agent.child_runs"
    assert len(journal.list_child_runs(turn["id"])) == 1 and not script.calls


def _publish_review(journal, session, turn):
    previous = journal.get_child_run("original")
    cid = "child_plot_review_completed"
    journal.register_child_run(
        child_run_id=cid, parent_turn_id=turn["id"], parent_attempt_id=previous["parent_attempt_id"],
        parent_run_id=previous["parent_run_id"], parent_task_id=turn["id"], spawn_identity=cid,
        call_id=cid, instruction="私有审查任务", profile=CHILD_PROFILE_READONLY, tools=["read_chapter"],
        material_refs=["plot:private-snapshot"], scope_fact=previous["scope_fact"], options={"role": "剧情逻辑审查员"},
    )
    attempt = journal.claim_child_attempt(cid, worker_id="seed")["attempt"]
    _archive_messages(
        journal, cid, attempt["attempt_id"], "seed", attempt["lease_token"],
        [UserMessage(content="私有剧情图快照"), _assistant_text("未发布的工具原文")],
    )
    published = "检查结论：灯塔的访客记录与离港时间矛盾。"
    stored = journal.put_tool_output(
        session_id=session["id"], content=published.encode("utf-8"), media_type="text/plain",
        source_call_id=cid, source_tool_name="delegate_readonly_analysis", turn_id=turn["id"],
    )
    journal.complete_child_attempt(
        attempt["attempt_id"], worker_id="seed", lease_token=attempt["lease_token"], status="succeeded",
        result={"findings": published[:4], "sources": [], "completion": "complete", "truncated": True,
                "result_ref": stored["artifact_id"], "result_sha256": stored["artifact_id"].removeprefix("sha256:")},
    )
    return journal.get_child_run(cid), published


def test_plot_reviewer_questions_only_use_published_findings_and_previous_clarifications(conversation):
    client, base, journal, session, turn, service, script = conversation
    review, findings = _publish_review(journal, session, turn)
    target = review["child_run_id"]
    for index, question in enumerate(("这处矛盾在哪里？", "那你刚才的解释是什么意思？")):
        script.output_text = ("请核对离港时间。", "应先确认离港时间是否晚于来访。")[index]
        reply = client.post(f"{base}/{target}/messages", json={"request_id": f"clarify-{index}", "message": question})
        assert reply.status_code == 200, reply.text
        client.portal.call(service._await_child_drivers)
        target = reply.json()["child"]["child_run_id"]
        row = journal.get_child_run(target)
        assert row["status"] == "succeeded" and row["result"]["completion"] == "complete", row
        assert row["profile"] == CHILD_PROFILE_READONLY and row["options"]["role"] == "剧情逻辑审查员"
        assert row["scope_fingerprint"] == review["scope_fingerprint"]
        assert not row["tools"] and not row["dependency_tools"] and not get_current_tools(script.calls[index].messages)
        dispatched = str(script.calls[index].messages)
        assert findings in dispatched and question in dispatched
        assert all(text not in dispatched for text in ("plot:private", "私有审查任务", "私有剧情图快照", "未发布的工具原文"))
        if index:
            assert "这处矛盾在哪里？" in dispatched and "请核对离港时间。" in dispatched
    assert len(script.calls) == 2
    assert journal.get_child_run(review["child_run_id"]) == review


def test_queued_review_clarification_rechecks_publication_before_dispatch(conversation, monkeypatch):
    client, base, journal, session, turn, service, script = conversation
    review, _ = _publish_review(journal, session, turn)
    monkeypatch.setattr(service, "schedule_child_driver", lambda _: None)
    url = f"{base}/{review['child_run_id']}/messages"
    body = {"request_id": "queued", "message": "离港时间有何矛盾？"}
    accepted = client.post(url, json=body)
    assert accepted.status_code == 200, accepted.text
    cid = accepted.json()["child"]["child_run_id"]
    journal.update_child_run(review["child_run_id"], result={**review["result"], "result_sha256": "invalid"})
    client.portal.call(service.run_pending_child_runs, "alpha")
    failed = journal.get_child_run(cid)
    assert failed["status"] == "failed" and failed["budget_reserved"] == 0
    assert client.post(url, json={**body, "request_id": "new"}).status_code == 409
    assert not script.calls


def test_plot_transcript_shows_the_assignment_and_keeps_complete_findings_readable(conversation):
    client, base, journal, session, turn, _, _ = conversation
    review, findings = _publish_review(journal, session, turn)
    url = f"{base}/{review['child_run_id']}"
    detail = client.get(f"{url}/transcript")
    assert detail.status_code == 200
    task, = [step for step in detail.json()["steps"] if step["kind"] == "task"]
    assert task["summary"] == review["instruction"]
    assert "私有剧情图快照" not in detail.text
    assert detail.json()["child"]["result"]["truncated"]
    assert client.get(f"{url}/result").json()["text"] == findings


def test_unpublished_plot_review_and_unverifiable_scope_are_not_general_conversations(conversation):
    client, base, journal, _, turn, _, script = conversation
    previous = journal.get_child_run("original")
    journal.register_child_run(
        child_run_id="child_plot_review_test", parent_turn_id=turn["id"],
        parent_attempt_id=previous["parent_attempt_id"], parent_run_id=previous["parent_run_id"],
        parent_task_id=turn["id"], spawn_identity="plot-spawn", call_id="plot-call",
        instruction="核查剧情图", tools=["read_chapter"], scope_fact=previous["scope_fact"],
    )
    journal.update_child_run("child_plot_review_test", status="succeeded")
    body = {"request_id": "blocked", "message": "她知道吗？"}
    plot = client.post(f"{base}/child_plot_review_test/messages", json=body)
    assert plot.status_code == 409 and "剧情图" in plot.json()["detail"]
    with journal._connect() as db:
        db.execute("UPDATE agent_v2_child_runs SET scope_fingerprint = 'invalid' WHERE child_run_id = 'original'")
    missing = client.post(f"{base}/original/messages", json=body)
    assert missing.status_code == 409
    assert missing.json()["detail"] == "无法确认协作助手上次可查阅的资料范围，不能继续追问。"
    assert len(journal.list_child_runs(turn["id"])) == 2 and not script.calls


def test_last_remaining_request_can_answer_a_failed_child_once(conversation):
    client, base, journal, _, turn, service, script = conversation
    journal.update_child_run("original", status="failed")
    service.agent_root_request_limit = 1
    url = f"{base}/original/messages"
    body = {"request_id": "last", "message": "可以再看一次吗？"}
    accepted = client.post(url, json=body)
    assert accepted.status_code == 200, accepted.text
    child = accepted.json()["child"]
    assert child["budget"]["granted"] == 1
    client.portal.call(service._await_child_drivers)
    assert client.post(url, json=body).json()["child"]["status"] == "succeeded"
    exhausted = client.post(url, json={**body, "request_id": "later"})
    assert exhausted.status_code == 409
    assert exhausted.json()["detail"] == "这项任务剩余的模型请求次数不足，无法继续追问协作助手。"
    assert len(journal.list_child_runs(turn["id"])) == 2 and len(script.calls) == 1


@pytest.mark.parametrize("action", ["cancel", "expire"])
def test_live_parent_keeps_one_request_and_pending_question_deduplicates(conversation, monkeypatch, action):
    client, base, journal, session, turn, service, script = conversation
    journal.update_turn(turn["id"], status="waiting_user")
    service.agent_root_request_limit = 3
    monkeypatch.setattr(service, "schedule_child_driver", lambda _: None)
    url = f"{base}/original/messages"
    body = {"request_id": "pending", "message": "关歌现在知道了吗？"}
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    child = response.json()["child"]
    cid = child["child_run_id"]
    assert child["budget"]["granted"] == 2
    assert client.post(url, json=body).json()["child"] == child
    assert client.post(f"{base}/{cid}/messages", json={**body, "request_id": "busy"}).status_code == 409
    if action == "cancel":
        assert client.post(f"{base}/{cid}/cancel").json()["changed"] is True
        assert journal.get_turn(turn["id"])["status"] == "waiting_user"
    else:
        with journal._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            journal._close_expired_turn_connection(db, turn_id=turn["id"], now=journal._store_now())
        assert journal.get_turn(turn["id"])["status"] == "expired"
    assert client.post(f"{base}/{cid}/cancel").json()["changed"] is False
    assert client.post(url, json=body).json()["child"]["status"] == "cancelled"
    event, = [item for item in journal.list_events(session["id"]) if item["type"] == "child_result"]
    assert event["payload"]["child_status"] == "cancelled"
    assert not script.calls


def test_author_follow_up_releases_grant_if_provider_cannot_start(conversation):
    client, base, journal, session, turn, service, _ = conversation

    def unavailable(**kwargs):
        raise RuntimeError("private provider configuration")

    service.stream_fn_factory = unavailable
    response = client.post(f"{base}/original/messages", json={"request_id": "q", "message": "复核一下"})
    assert response.status_code == 200, response.text
    cid = response.json()["child"]["child_run_id"]
    client.portal.call(service._await_child_drivers)
    row = journal.get_child_run(cid)
    assert row["status"] == "failed" and row["error_code"] == "provider_unavailable"
    assert row["budget_reserved"] == 0 and len(journal.list_turns(session["id"])) == 1
    event, = journal.list_events(session["id"], public=True)
    assert event["payload"]["child_status"] == "failed"
    assert "private provider configuration" not in str(event)
