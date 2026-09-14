from __future__ import annotations

import asyncio

import pytest

from backend.agent import AgentStore
from backend.agent_runtime_store import AgentRuntimeStore, RuntimeStoreError
from backend.story_state import StoryStateStore


def _runtime(tmp_path, project_id: str = "alpha"):
    story_store = StoryStateStore(tmp_path, project_id=project_id)
    sessions = AgentStore(story_store)
    session = sessions.create_session(project_id)
    return story_store, AgentRuntimeStore(story_store), session["id"]


def test_create_logical_run_creates_attempt_and_first_event(tmp_path) -> None:
    _story_store, runtime, session_id = _runtime(tmp_path)

    created = runtime.create_logical_run(
        project_id="alpha",
        session_id=session_id,
        prompt="读取故事线",
        request_id="request-1",
    )

    assert created["run"]["status"] == "queued"
    assert created["run"]["current_attempt_no"] == 1
    assert created["attempt"]["attempt_no"] == 1
    assert created["attempt"]["pydantic_run_id"]
    assert created["event"]["sequence"] == 1
    assert created["event"]["type"] == "run_queued"


def test_runtime_store_rejects_cross_project_reads_and_duplicate_active_attempt(tmp_path) -> None:
    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="读", request_id="request-1"
    )

    assert runtime.get_run(created["run"]["id"], project_id="beta") is None
    with pytest.raises(RuntimeStoreError, match="active attempt"):
        runtime.create_attempt(
            project_id="alpha",
            run_id=created["run"]["id"],
            trigger="retry",
            base_history_json="[]",
        )


def test_safe_history_round_trips_and_failed_retry_uses_base_history(tmp_path) -> None:
    _story_store, runtime, session_id = _runtime(tmp_path)

    from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelRequest, UserPromptPart

    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="读", request_id="request-1"
    )
    safe_history = [ModelRequest(parts=[UserPromptPart("safe history")])]
    runtime.complete_attempt(
        project_id="alpha",
        attempt_id=created["attempt"]["id"],
        status="succeeded",
        message_history=safe_history,
    )
    runtime.set_run_status(project_id="alpha", run_id=created["run"]["id"], status="succeeded")

    next_run = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="继续", request_id="request-2"
    )
    assert ModelMessagesTypeAdapter.validate_json(next_run["attempt"]["base_history_json"])[0].parts[0].content == "safe history"
    runtime.complete_attempt(
        project_id="alpha",
        attempt_id=next_run["attempt"]["id"],
        status="failed",
        message_history=safe_history,
    )

    failed_attempt = runtime.create_attempt(
        project_id="alpha",
        run_id=next_run["run"]["id"],
        trigger="retry",
        base_history_json=next_run["attempt"]["base_history_json"],
    )
    dangling = safe_history + [ModelRequest(parts=[UserPromptPart("partial tool protocol")])]
    runtime.complete_attempt(
        project_id="alpha",
        attempt_id=failed_attempt["id"],
        status="failed",
        message_history=dangling,
    )
    retry = runtime.retry_attempt(project_id="alpha", run_id=next_run["run"]["id"])

    assert retry["trigger"] == "retry"
    assert retry["base_history_json"] == next_run["attempt"]["base_history_json"]
    assert "partial tool protocol" not in retry["base_history_json"]


def test_pydantic_history_serialization_is_not_rebuilt_from_product_messages(tmp_path) -> None:
    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="读", request_id="request-1"
    )
    encoded = created["attempt"]["base_history_json"]
    assert encoded == "[]"
    assert runtime.decode_history(encoded) == []


def test_resolved_approval_creates_a_new_attempt_with_server_deferred_results(tmp_path) -> None:
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.tools import DeferredToolRequests
    from pydantic_ai.messages import ToolCallPart

    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(project_id="alpha", session_id=session_id, prompt="写入", request_id="request-approval")
    requests = DeferredToolRequests(
        approvals=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="write-1")]
    )
    history = [ModelRequest(parts=[UserPromptPart("写入")])]
    runtime.complete_attempt(
        project_id="alpha",
        attempt_id=created["attempt"]["id"],
        status="completed",
        message_history=history,
        deferred_requests=requests,
    )
    approvals = runtime.create_approval_batch(
        project_id="alpha",
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        requests=requests,
    )
    resolved = runtime.resolve_approval(
        project_id="alpha",
        run_id=created["run"]["id"],
        approval_id=approvals[0]["id"],
        decision="approved",
        decision_version=1,
        decided_by="author",
    )
    assert resolved["status"] == "approved"
    resumed = runtime.create_approval_resume_attempt(
        project_id="alpha", run_id=created["run"]["id"], batch_id=approvals[0]["batch_id"]
    )

    assert resumed["trigger"] == "approval_resume"
    assert resumed["pydantic_run_id"] != created["attempt"]["pydantic_run_id"]
    deferred_results = runtime.decode_deferred_results(resumed["deferred_results_json"])
    assert deferred_results.approvals["write-1"].kind == "tool-approved"


def test_expired_approval_cannot_be_approved_and_is_marked_expired(tmp_path) -> None:
    from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
    from pydantic_ai.tools import DeferredToolRequests

    story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="写入", request_id="request-expired"
    )
    requests = DeferredToolRequests(
        approvals=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="write-expired")]
    )
    history = [ModelRequest(parts=[UserPromptPart("写入")])]
    runtime.complete_attempt(
        project_id="alpha",
        attempt_id=created["attempt"]["id"],
        status="completed",
        message_history=history,
        deferred_requests=requests,
    )
    approvals = runtime.create_approval_batch(
        project_id="alpha",
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        requests=requests,
    )
    with story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_approvals SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (approvals[0]["id"],),
        )

    with pytest.raises(RuntimeStoreError, match="expired"):
        runtime.resolve_approval(
            project_id="alpha",
            run_id=created["run"]["id"],
            approval_id=approvals[0]["id"],
            decision="approved",
            decision_version=1,
            decided_by="author",
        )

    expired = runtime.get_approval(
        approvals[0]["id"], project_id="alpha", run_id=created["run"]["id"]
    )
    assert expired["status"] == "expired"


def test_deferred_attempt_finalization_atomically_persists_waiting_state_approvals_and_event(tmp_path) -> None:
    from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
    from pydantic_ai.tools import DeferredToolRequests

    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="确认写入", request_id="request-atomic-deferred"
    )
    claimed = runtime.claim_attempt(
        project_id="alpha", attempt_id=created["attempt"]["id"], worker_id="worker-atomic"
    )
    assert claimed is not None
    requests = DeferredToolRequests(
        approvals=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="atomic-write-1")]
    )

    finalized = runtime.complete_deferred_attempt(
        project_id="alpha",
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        lease_token=claimed.lease_token,
        message_history=[ModelRequest(parts=[UserPromptPart("确认写入")])],
        deferred_requests=requests,
        usage={"requests": 1, "tool_calls": 0},
        active_elapsed_ms=42,
        previews={"atomic-write-1": {"tool_name": "write_story", "risks": [{"code": "review"}]}},
    )

    assert finalized["run"]["status"] == "waiting_approval"
    assert finalized["attempt"]["status"] == "completed"
    assert finalized["attempt"]["approval_batch_id"]
    assert len(finalized["approvals"]) == 1
    assert [event["type"] for event in finalized["events"]] == ["approval_required"]
    assert runtime.events(project_id="alpha", run_id=created["run"]["id"])[-1]["type"] == "approval_required"


def test_cancel_while_waiting_approval_expires_pending_calls_without_resume(tmp_path) -> None:
    from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
    from pydantic_ai.tools import DeferredToolRequests

    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="写入", request_id="request-cancel-approval"
    )
    requests = DeferredToolRequests(
        approvals=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="write-cancel")]
    )
    history = [ModelRequest(parts=[UserPromptPart("写入")])]
    runtime.complete_attempt(
        project_id="alpha",
        attempt_id=created["attempt"]["id"],
        status="completed",
        message_history=history,
        deferred_requests=requests,
    )
    approvals = runtime.create_approval_batch(
        project_id="alpha",
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        requests=requests,
    )

    canceled = runtime.request_cancel(project_id="alpha", run_id=created["run"]["id"])

    assert canceled["status"] == "canceled"
    assert runtime.get_approval(
        approvals[0]["id"], project_id="alpha", run_id=created["run"]["id"]
    )["status"] == "expired"
    assert runtime.approval_batch_ready(
        project_id="alpha", run_id=created["run"]["id"], batch_id=approvals[0]["batch_id"]
    ) is False
    with pytest.raises(RuntimeStoreError, match="expired"):
        runtime.create_approval_resume_attempt(
            project_id="alpha", run_id=created["run"]["id"], batch_id=approvals[0]["batch_id"]
        )


def test_expired_attempt_lease_becomes_outcome_unknown_instead_of_being_retried(tmp_path) -> None:
    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="后台运行", request_id="request-lease-expired"
    )
    claimed = runtime.claim_attempt(
        project_id="alpha", attempt_id=created["attempt"]["id"], worker_id="worker-a", lease_seconds=120
    )
    assert claimed is not None

    with _story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_run_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (created["attempt"]["id"],),
        )

    recovered = runtime.recover_expired_attempts(project_id="alpha")

    assert recovered == [created["attempt"]["id"]]
    run = runtime.get_run(created["run"]["id"], project_id="alpha")
    attempt = runtime.get_attempt(created["attempt"]["id"], project_id="alpha")
    assert run["status"] == "outcome_unknown"
    assert attempt["status"] == "outcome_unknown"
    assert runtime.next_queued_attempt(project_id="alpha") is None
    assert runtime.events(project_id="alpha", run_id=run["id"])[-1]["type"] == "run_outcome_unknown"


def test_late_success_cannot_overwrite_recovered_outcome_unknown(tmp_path) -> None:
    story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="可能已经完成的请求", request_id="request-late-success"
    )
    claimed = runtime.claim_attempt(
        project_id="alpha", attempt_id=created["attempt"]["id"], worker_id="worker-late-success"
    )
    assert claimed is not None

    with story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_run_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (created["attempt"]["id"],),
        )
    runtime.recover_expired_attempts(project_id="alpha")

    with pytest.raises(RuntimeStoreError, match="lease"):
        runtime.finalize_success(
            project_id="alpha",
            run_id=created["run"]["id"],
            attempt_id=created["attempt"]["id"],
            lease_token=claimed.lease_token,
            session_id=session_id,
            output="迟到的成功结果",
            message_history=[],
            context_snapshot={"project_id": "alpha"},
            usage={"requests": 1},
        )

    run = runtime.get_run(created["run"]["id"], project_id="alpha")
    assert run["status"] == "outcome_unknown"
    assert run["attempts"][0]["status"] == "outcome_unknown"
    assert story_store is not None


def test_finalize_success_commits_product_message_and_final_event_together(tmp_path) -> None:
    _story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="完成一次安全回复", request_id="request-finalize-success"
    )
    claimed = runtime.claim_attempt(
        project_id="alpha", attempt_id=created["attempt"]["id"], worker_id="worker-finalize-success"
    )
    assert claimed is not None

    finalized = runtime.finalize_success(
        project_id="alpha",
        run_id=created["run"]["id"],
        attempt_id=created["attempt"]["id"],
        lease_token=claimed.lease_token,
        session_id=session_id,
        output="已完成安全回复",
        message_history=[],
        context_snapshot={"project_id": "alpha"},
        usage={"requests": 1, "tool_calls": 0},
    )

    assert finalized["run"]["status"] == "succeeded"
    assert finalized["attempt"]["status"] == "succeeded"
    assert finalized["message"]["role"] == "assistant"
    assert finalized["message"]["content"]["text"] == "已完成安全回复"
    assert finalized["event"]["type"] == "final_message"
    assert finalized["event"]["payload"]["message_id"] == finalized["message"]["id"]


def test_generic_terminal_helpers_cannot_reopen_outcome_unknown(tmp_path) -> None:
    story_store, runtime, session_id = _runtime(tmp_path)
    created = runtime.create_logical_run(
        project_id="alpha", session_id=session_id, prompt="需要人工核对", request_id="request-terminal-guard"
    )
    claimed = runtime.claim_attempt(
        project_id="alpha", attempt_id=created["attempt"]["id"], worker_id="worker-terminal-guard"
    )
    assert claimed is not None
    with story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_run_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (created["attempt"]["id"],),
        )
    runtime.recover_expired_attempts(project_id="alpha")

    with pytest.raises(RuntimeStoreError, match="outcome_unknown"):
        runtime.complete_attempt(
            project_id="alpha",
            attempt_id=created["attempt"]["id"],
            status="succeeded",
            message_history=[],
        )
    with pytest.raises(RuntimeStoreError, match="outcome_unknown"):
        runtime.set_run_status(project_id="alpha", run_id=created["run"]["id"], status="succeeded")
