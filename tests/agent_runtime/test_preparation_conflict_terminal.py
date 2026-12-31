"""An intact lease must not be abandoned on a checkpoint read conflict."""
import asyncio

from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.types import UserMessage, message_to_json
from backend.agent_store import AgentConflict
from test_core_service_flow import (
    CORE, StopReason, _resolve_and_wait, _said, _service, _submit_and_wait, _text,
    core_script, stepping, tool_call,
)


def test_checkpoint_preparation_conflict_stops_explicitly_without_a_model_request(tmp_path, monkeypatch):
    script = core_script(output_text="must not dispatch")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha")

    def conflict(**kwargs):
        raise AgentConflict("暂停 checkpoint transcript 消息数量不匹配")

    monkeypatch.setattr(service, "_prepare_claimed_run", conflict)
    turn = _submit_and_wait(service, session["id"], "broken-checkpoint", "继续已批准的修改", {"failed", "succeeded"})
    assert turn["status"] == "failed"
    assert turn["error_code"] == "agent_preparation_conflict"
    assert "checkpoint" in turn["error_message"]
    assert "HTTP" not in turn["error_message"]
    assert not script.calls
    events = journal.list_events(session["id"], limit=100)
    failed = [event for event in events if event["type"] == "run_failed"]
    assert len(failed) == 1 and failed[0]["payload"]["retryable"] is False
    assert not any(event["type"] == "run_unknown" for event in events)


def test_fenced_worker_does_not_finalize_another_owners_attempt(tmp_path, monkeypatch):
    script = core_script(output_text="must not dispatch")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha")
    turn = journal.create_turn(session["id"], request_id="fenced-preparation", prompt="继续")
    attempt = journal.get_attempt(turn["current_attempt_id"])

    def conflict(**kwargs):
        with journal._connect() as connection:
            connection.execute(
                "UPDATE agent_v2_attempts SET worker_id='replacement-owner', lease_token='replacement-lease' WHERE id=?",
                (attempt["id"],),
            )
        raise AgentConflict("agent attempt lease is no longer active")

    monkeypatch.setattr(service, "_prepare_claimed_run", conflict)
    asyncio.run(service._run_turn(
        "alpha", session["id"], turn["id"], attempt_id=attempt["id"], run_id=attempt["run_id"],
        token=CancellationToken("fenced-test"), provider="fixture", model="fixture", reasoning_effort="none",
    ))
    current = journal.get_attempt(attempt["id"])
    assert current["status"] == "running" and current["worker_id"] == "replacement-owner"
    assert current["lease_token"] == "replacement-lease"
    assert not script.calls
    assert not any(event["type"] in {"run_failed", "run_unknown"} for event in journal.list_events(session["id"]))


def test_approval_resumes_a_large_multipage_checkpoint_and_writes_only_once(tmp_path):
    target = tmp_path / "out.md"
    target.write_text("original", encoding="utf-8")
    script = stepping(
        _said(tool_call("read-before-write", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("approved-write", "write_file", {"path": "out.md", "content": "approved content"}), stop=StopReason.TOOL_USE),
        _said(_text("written")),
    )
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    journal.update_session_history(session["id"], [
        message_to_json(UserMessage(content=f"Earlier {i}: " + "x" * 1000)) for i in range(588)
    ])
    waiting = _submit_and_wait(service, session["id"], "large-approved-write", "修改 out.md", {"waiting_user", "failed"})
    assert waiting["status"] == "waiting_user"
    assert target.read_text(encoding="utf-8") == "original"
    checkpoint = journal.load_checkpoint_record(waiting["id"])
    assert checkpoint["payload"]["transcript_ref"]["snapshot_message_count"] > 500
    done = _resolve_and_wait(service, session["id"], waiting["id"], {"succeeded", "failed"}, approved=True)
    assert done["status"] == "succeeded", done
    assert target.read_text(encoding="utf-8") == "approved content"
    assert len(script.calls) == 3
    operations = journal.list_operations(waiting["id"])
    assert len(operations) == 1 and operations[0]["status"] == "applied"
    interaction = journal.list_interactions(waiting["id"])[0]
    repeated = _resolve_and_wait(
        service, session["id"], waiting["id"], {"succeeded", "failed"},
        approved=True, interaction_id=interaction["id"], version=interaction["version"],
    )
    assert repeated["status"] == "succeeded" and len(script.calls) == 3
    assert len(journal.list_operations(waiting["id"])) == 1


def test_resume_conflict_stops_explicitly_without_provider_http_409_disguise(tmp_path, monkeypatch):
    script = core_script(output_text="must not dispatch")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha")

    async def conflict(**kwargs):
        raise AgentConflict("checkpoint 的指令指纹为空或已变化，不能按旧快照恢复")

    monkeypatch.setattr(service, "_drive_harness", conflict)
    turn = _submit_and_wait(service, session["id"], "resume-conflict", "继续修改", {"failed", "succeeded"})
    assert turn["status"] == "failed"
    assert turn["error_code"] == "agent_state_conflict"
    assert "checkpoint 的指令指纹为空或已变化" in turn["error_message"]
    assert "HTTP 409" not in turn["error_message"]
    assert "provider=" not in turn["error_message"]
    assert "诊断：" not in turn["error_message"]
    assert not script.calls
    events = journal.list_events(session["id"], limit=100)
    failed = [event for event in events if event["type"] == "run_failed"]
    assert len(failed) == 1 and failed[0]["payload"]["retryable"] is False


def test_book_style_profile_change_while_suspended_does_not_break_resume(tmp_path):
    from backend.agent_service import AgentService
    from backend.agent_store import AgentStore
    from backend.agent_tools import build_story_tool_registry
    from backend.story_state import StoryStateStore

    script = stepping(
        _said(tool_call("q1", "ask_user_question", {
            "question": "先怎么改第五章？", "options": ["留两枚", "不改"],
        }), stop=StopReason.TOOL_USE),
        _said(_text("已按你的回答继续。")),
        _said(_text("新回合已读取新文风。")),
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        tool_routing_mode="routed",
        heartbeat_interval=0.02,
    )
    journal = AgentStore(store)
    book_bp = store.blueprint_service()

    def _adopt_book(content, op_id):
        cur = book_bp.current("book")
        saved = book_bp.save_draft(
            scope_key="book",
            content=content,
            base_content_hash=cur["content_hash"],
            base_adopted_revision_id=cur["adopted_revision_id"],
            base_book_revision_id=cur["adopted_revision_id"],
            operation_id=f"save-{op_id}",
        )
        book_bp.adopt(
            draft_id=saved["draft_id"],
            expected_draft_revision=saved["revision"],
            expected_current_hash=cur["content_hash"],
            expected_adopted_revision_id=cur["adopted_revision_id"],
            operation_id=f"adopt-{op_id}",
        )

    _adopt_book(
        {
            "premise": "矿坑少年",
            "style_requirements": "短句为主，克制白描。",
        },
        "v1",
    )
    session = service.create_session("alpha", authorization_mode="ask")
    waiting = _submit_and_wait(service, session["id"], "style-freeze-turn-1", "改第五章", {"waiting_user", "failed"})
    assert waiting["status"] == "waiting_user", waiting

    # Simulate adopting a book blueprint revision with a new style_profile while suspended.
    _adopt_book(
        {
            "premise": "矿坑少年",
            "style_requirements": "短句为主，克制白描。",
            "style_profile": {
                "anti_ai_strictness": "standard",
                "default_scene_type": "auto",
                "dialogue_ratio_hint": "0.25",
            },
        },
        "v2",
    )

    resumed = _resolve_and_wait(
        service, session["id"], waiting["id"], {"succeeded", "failed"}, answer="留两枚",
    )
    assert resumed["status"] == "succeeded", resumed
    assert resumed["assistant_text"] == "已按你的回答继续。"
    resumed_system = str(script.calls[1][1].messages[0].content)
    assert "对话占比参考 0.25" not in resumed_system

    # A brand-new turn picks up the updated book blueprint style profile.
    next_turn = _submit_and_wait(service, session["id"], "style-freeze-turn-2", "继续写第六章", {"succeeded", "failed"})
    # A new chapter request is a planning turn. The fixture supplies prose
    # without a graph, so the host must refuse it while using the new style.
    assert next_turn["error_code"] == "plot_incomplete", next_turn
    next_system = str(script.calls[2][1].messages[0].content)
    assert "对话占比参考 0.25" in next_system
