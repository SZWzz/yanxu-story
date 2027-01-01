from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend.agent_store import AGENT_SCHEMA_VERSION, AgentConflict, AgentStore  # noqa: E402
from backend.agent_contracts import AgentContextCompressionCreateRequest  # noqa: E402
from backend.agent_context_compaction import (  # noqa: E402
    IncompleteToolBatchError,
    chunk_transcript_for_summary,
    split_history_for_projection,
)
from backend.agent_service import AgentService  # noqa: E402
from backend.ai import ProviderUnavailable  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.agent_core.cancellation import CancellationToken  # noqa: E402
from backend.agent_harness import instructions_for  # noqa: E402
from backend.agent_tools import AgentToolContext  # noqa: E402
from backend.agent_tool_provenance import PROVENANCE_KEY, classify_tool_sources  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def _store(root: Path, project_id: str = "alpha") -> AgentStore:
    return AgentStore(StoryStateStore(root / project_id, project_id=project_id))


def test_context_compression_create_contract_accepts_a_retry_parent():
    request = AgentContextCompressionCreateRequest.model_validate({
        "operation_id": "compress-retry-child",
        "retry_of_operation_id": "compress-unknown-parent",
        "context": {"scope": "author"},
    })

    assert request.retry_of_operation_id == "compress-unknown-parent"


def test_compression_operation_preview_confirmation_and_history_preservation(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="第一章")
    original = [
        {"role": "user", "content": "我希望结尾出现灯塔"},
        {"role": "assistant", "content": "人物决定返回海边。"},
    ]
    store.update_session_history(session["id"], original)
    source_fingerprint = store.session_history_fingerprint(session["id"])
    created, is_new = store.create_context_compression_operation(
        session["id"], operation_id="compress-1", request_hash="request-hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered-1",
        scope_fingerprint="scope-1",
        covered_message_count=2, expected_checkpoint_version=0,
    )
    assert is_new is True
    assert created["status"] == "running"
    preview = store.complete_context_compression("compress-1", summary="作者希望结尾出现灯塔；人物决定返回海边。")
    assert preview["status"] == "preview_ready"

    confirmed = store.confirm_context_compression(
        "compress-1", expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint, scope_fingerprint="scope-1",
    )
    repeated_confirmation = store.confirm_context_compression(
        "compress-1", expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint, scope_fingerprint="scope-1",
    )

    assert confirmed["status"] == "confirmed"
    assert repeated_confirmation == confirmed
    assert store.get_context_checkpoint(session["id"]) == {
        "project_id": "alpha", "session_id": session["id"], "version": 1,
        "summary": "作者希望结尾出现灯塔；人物决定返回海边。",
        "source_history_fingerprint": source_fingerprint, "covered_history_fingerprint": "covered-1",
        "covered_message_count": 2,
        "scope_fingerprint": "scope-1", "operation_id": "compress-1",
        "stable_receipts": [],
    }
    assert store.get_session(session["id"])["message_history"] == original

    duplicate, is_new = store.create_context_compression_operation(
        session["id"], operation_id="compress-1", request_hash="request-hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered-1",
        scope_fingerprint="scope-1",
        covered_message_count=2, expected_checkpoint_version=0,
    )
    assert is_new is False
    assert duplicate["status"] == "confirmed"
    with pytest.raises(AgentConflict, match="request|operation"):
        store.create_context_compression_operation(
            session["id"], operation_id="compress-1", request_hash="changed-request",
            source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered-1",
            scope_fingerprint="scope-1",
            covered_message_count=2, expected_checkpoint_version=0,
        )


def test_runtime_checkpoint_publication_is_lease_and_transcript_head_guarded(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="runtime-checkpoint", prompt="继续整理")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="runtime-worker")
    assert attempt is not None
    head = store.append_runtime_tool_batch(
        attempt["id"],
        [
            {
                "role": "assistant",
                "content": [{"type": "toolCall", "id": "call-one", "name": "read", "arguments": {}}],
            },
            {"role": "tool", "tool_call_id": "call-one", "content": "资料已读取"},
        ],
        worker_id="runtime-worker",
        lease_token=attempt["lease_token"],
    )
    values = {
        "attempt_id": attempt["id"],
        "operation_id": "runtime-checkpoint-v1",
        "request_hash": "a" * 64,
        "summary": "此前读取了资料，结果为资料已读取。",
        "source_history_fingerprint": "b" * 64,
        "covered_history_fingerprint": "c" * 64,
        "scope_fingerprint": "d" * 64,
        "covered_message_count": 2,
        "expected_checkpoint_version": 0,
        "expected_head_revision": head["head_revision"],
        "worker_id": "runtime-worker",
        "lease_token": attempt["lease_token"],
        "stable_receipts": [],
        "summary_usage": {"requests": 1, "input_tokens": 100, "output_tokens": 24},
    }

    checkpoint = store.publish_runtime_context_checkpoint(**values)
    assert checkpoint["version"] == 1
    assert checkpoint["summary"] == values["summary"]
    assert store.get_context_checkpoint(session["id"]) == checkpoint

    next_head = store.append_runtime_tool_batch(
        attempt["id"],
        [
            {
                "role": "assistant",
                "content": [{"type": "toolCall", "id": "call-two", "name": "read", "arguments": {}}],
            },
            {"role": "tool", "tool_call_id": "call-two", "content": "新资料"},
        ],
        worker_id="runtime-worker",
        lease_token=attempt["lease_token"],
    )
    stale_values = {
        **values,
        "operation_id": "runtime-checkpoint-v2",
        "request_hash": "e" * 64,
        "expected_checkpoint_version": checkpoint["version"],
        "expected_head_revision": head["head_revision"],
    }
    with pytest.raises(AgentConflict, match="history|head|changed"):
        store.publish_runtime_context_checkpoint(**stale_values)
    assert next_head["head_revision"] > head["head_revision"]
    assert store.get_context_checkpoint(session["id"]) == checkpoint


def test_runtime_checkpoint_publication_completes_its_durable_running_operation(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="runtime-durable-operation", prompt="继续")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="runtime-worker")
    assert attempt is not None
    head = store.append_runtime_tool_batch(
        attempt["id"],
        [
            {
                "role": "assistant",
                "content": [{"type": "toolCall", "id": "durable-call", "name": "read_file", "arguments": {}}],
            },
            {"role": "toolResult", "tool_call_id": "durable-call", "tool_name": "read_file", "content": "结果"},
        ],
        worker_id="runtime-worker",
        lease_token=attempt["lease_token"],
    )
    fingerprint = store.session_history_fingerprint(session["id"])
    values = {
        "session_id": session["id"],
        "operation_id": "runtime-durable-compression",
        "request_hash": "a" * 64,
        "source_history_fingerprint": fingerprint,
        "covered_history_fingerprint": "b" * 64,
        "scope_fingerprint": "c" * 64,
        "covered_message_count": 2,
        "expected_checkpoint_version": 0,
    }
    operation, created = store.create_context_compression_operation(**values)
    assert created is True
    assert operation["status"] == "running"

    checkpoint = store.publish_runtime_context_checkpoint(
        attempt_id=attempt["id"],
        operation_id=values["operation_id"],
        request_hash=values["request_hash"],
        summary="服务端先登记，再原子完成检查点。",
        source_history_fingerprint=fingerprint,
        covered_history_fingerprint=values["covered_history_fingerprint"],
        scope_fingerprint=values["scope_fingerprint"],
        covered_message_count=2,
        expected_checkpoint_version=0,
        expected_head_revision=head["head_revision"],
        worker_id="runtime-worker",
        lease_token=attempt["lease_token"],
        summary_usage={"requests": 1, "input_tokens": 400, "output_tokens": 20},
    )

    assert checkpoint["version"] == 1
    assert checkpoint["summary"] == "服务端先登记，再原子完成检查点。"
    assert store.get_context_compression_operation(values["operation_id"])["status"] == "confirmed"


def test_runtime_projection_splits_only_at_complete_tool_batch_boundaries():
    history = [
        {"role": "user", "content": "旧任务"},
        {"role": "assistant", "content": "旧任务已完成"},
        {
            "role": "assistant",
            "content": [
                {"type": "toolCall", "id": "call-a", "name": "read", "arguments": {}},
                {"type": "toolCall", "id": "call-b", "name": "read", "arguments": {}},
            ],
        },
        {"role": "toolResult", "tool_call_id": "call-a", "content": "A" * 2_000},
        {"role": "toolResult", "tool_call_id": "call-b", "content": "B" * 2_000},
        {"role": "user", "content": "当前请求"},
    ]

    covered, recent = split_history_for_projection(history, keep_recent_tokens=64)

    assert covered + recent == history
    assert [item["role"] for item in covered[-3:]] == ["assistant", "toolResult", "toolResult"]
    assert recent == [{"role": "user", "content": "当前请求"}]


def test_latest_compression_failure_surfaces_without_resurfacing_an_older_preview(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    history_fingerprint = store.session_history_fingerprint(session["id"])
    common = {
        "session_id": session["id"],
        "source_history_fingerprint": history_fingerprint,
        "covered_history_fingerprint": "covered",
        "scope_fingerprint": "scope",
        "covered_message_count": 0,
        "expected_checkpoint_version": 0,
    }
    store.create_context_compression_operation(operation_id="older-preview", request_hash="one", **common)
    store.complete_context_compression("older-preview", summary="旧摘要")
    store.create_context_compression_operation(operation_id="newer-failed", request_hash="two", **common)
    store.set_context_compression_status(
        "newer-failed", status="failed", error_code="provider_failed", error_message="失败",
    )

    latest = store.get_latest_recoverable_context_compression_operation(session["id"])
    assert latest is not None
    assert latest["operation_id"] == "newer-failed"
    assert latest["status"] == "failed"
    assert latest["error_message"] == "失败"


def test_latest_recoverable_compression_returns_session_local_preview_and_unknown(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    history_fingerprint = store.session_history_fingerprint(session["id"])
    store.create_context_compression_operation(
        session["id"], operation_id="recover-preview", request_hash="preview",
        source_history_fingerprint=history_fingerprint, covered_history_fingerprint="covered",
        scope_fingerprint="scope", covered_message_count=0, expected_checkpoint_version=0,
    )
    store.complete_context_compression("recover-preview", summary="预览摘要")

    assert store.get_latest_recoverable_context_compression_operation(session["id"])["operation_id"] == "recover-preview"
    store.set_context_compression_status(
        "recover-preview", status="outcome_unknown", error_code="unknown", error_message="未知",
    )
    assert store.get_latest_recoverable_context_compression_operation(session["id"])["status"] == "outcome_unknown"


def test_explicit_compression_retry_links_unknown_parent_without_publishing_checkpoint(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    store.update_session_history(session["id"], [{"role": "user", "content": "保留灯塔里的信"}])
    history_fingerprint = store.session_history_fingerprint(session["id"])
    common = {
        "session_id": session["id"],
        "source_history_fingerprint": history_fingerprint,
        "covered_history_fingerprint": "covered-history",
        "scope_fingerprint": "author-scope",
        "covered_message_count": 1,
        "expected_checkpoint_version": 0,
    }
    store.create_context_compression_operation(
        operation_id="compress-unknown-parent", request_hash="parent-request", **common,
    )
    parent = store.set_context_compression_status(
        "compress-unknown-parent", status="outcome_unknown",
        error_code="process_restarted", error_message="重启后无法确认摘要结果",
    )

    retry, created = store.create_context_compression_operation(
        operation_id="compress-explicit-retry", request_hash="retry-request",
        retry_of_operation_id="compress-unknown-parent", **common,
    )

    assert created is True
    assert retry["status"] == "running"
    assert retry["retry_of_operation_id"] == "compress-unknown-parent"
    assert parent["status"] == "outcome_unknown"
    assert store.get_context_checkpoint(session["id"]) is None


def test_explicit_compression_retry_rejects_non_unknown_or_changed_source(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    history_fingerprint = store.session_history_fingerprint(session["id"])
    common = {
        "session_id": session["id"],
        "source_history_fingerprint": history_fingerprint,
        "covered_history_fingerprint": "covered-history",
        "scope_fingerprint": "author-scope",
        "covered_message_count": 0,
        "expected_checkpoint_version": 0,
    }
    store.create_context_compression_operation(
        operation_id="compress-not-unknown", request_hash="parent-request", **common,
    )

    with pytest.raises(AgentConflict, match="outcome-unknown"):
        store.create_context_compression_operation(
            operation_id="compress-retry-before-unknown", request_hash="retry-request",
            retry_of_operation_id="compress-not-unknown", **common,
        )

    store.set_context_compression_status(
        "compress-not-unknown", status="outcome_unknown",
        error_code="process_restarted", error_message="结果未知",
    )
    with pytest.raises(AgentConflict, match="source changed"):
        store.create_context_compression_operation(
            operation_id="compress-retry-changed-source", request_hash="retry-request",
            retry_of_operation_id="compress-not-unknown",
            **{**common, "scope_fingerprint": "different-scope"},
        )


def test_compression_confirmation_refuses_stale_source_and_checkpoint_version(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    store.update_session_history(session["id"], [{"role": "user", "content": "第一句"}])
    source_fingerprint = store.session_history_fingerprint(session["id"])
    store.create_context_compression_operation(
        session["id"], operation_id="compress-stale", request_hash="hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered",
        scope_fingerprint="scope",
        covered_message_count=1, expected_checkpoint_version=0,
    )
    store.complete_context_compression("compress-stale", summary="摘要")
    store.update_session_history(session["id"], [
        {"role": "user", "content": "第一句"}, {"role": "user", "content": "新消息"},
    ])

    with pytest.raises(AgentConflict, match="stale|changed|version"):
        store.confirm_context_compression(
            "compress-stale", expected_checkpoint_version=0,
            source_history_fingerprint=source_fingerprint, scope_fingerprint="scope",
        )
    assert store.get_context_checkpoint(session["id"]) is None
    assert store.get_context_compression_operation("compress-stale")["status"] == "preview_ready"


def test_compression_service_generates_a_reviewable_summary_without_tools(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(output_text="摘要草案：作者要让主角在灯塔找到父亲的信。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    store.update_session_history(session["id"], [
        {"role": "user", "content": "让主角在灯塔找到父亲的信。"},
        {"role": "assistant", "content": "这是作者要求的方向。"},
    ])

    preview = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="compress-service-1", context={"scope": "author"},
    ))

    assert preview["status"] == "preview_ready", f"{preview.get('error_code')} {preview.get('error_message')} calls={len(script.calls)}"
    assert preview["summary"] == "摘要草案：作者要让主角在灯塔找到父亲的信。"
    assert preview["covered_message_count"] == 2
    assert script.requested_names == []
    assert "灯塔" in str(script.calls[0].messages)


def test_service_explicitly_retries_unknown_compression_with_persisted_parent(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(output_text="重试生成的摘要候选。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    store.update_session_history(session["id"], [
        {"role": "user", "content": "原始消息仍留在记录里"},
        {"role": "assistant", "content": "旧操作结果未知"},
    ])
    context = {"scope": "author"}
    snapshot = service._context_compression_snapshot("alpha", session["id"], context)
    store.create_context_compression_operation(
        session["id"], operation_id="compress-service-unknown", request_hash="unknown-request",
        source_history_fingerprint=snapshot["source_history_fingerprint"],
        covered_history_fingerprint=snapshot["covered_history_fingerprint"],
        scope_fingerprint=snapshot["scope_fingerprint"],
        covered_message_count=len(snapshot["scoped_history"]), expected_checkpoint_version=0,
    )
    store.set_context_compression_status(
        "compress-service-unknown", status="outcome_unknown",
        error_code="process_restarted", error_message="重启后无法确认摘要结果",
    )

    retry = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="compress-service-retry",
        retry_of_operation_id="compress-service-unknown", context=context,
    ))

    assert retry["status"] == "preview_ready"
    assert retry["retry_of_operation_id"] == "compress-service-unknown"
    assert retry["source_history_fingerprint"] == snapshot["source_history_fingerprint"]
    assert store.get_context_compression_operation("compress-service-unknown")["status"] == "outcome_unknown"
    assert store.get_context_checkpoint(session["id"]) is None
    assert len(script.calls) == 1


def test_compression_service_chunks_history_over_legacy_source_limit(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(output_text="已覆盖全部历史片段的摘要候选。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    history = [
        {"role": "user", "content": f"来源标记-{index:03d} " + "界" * 1_100}
        for index in range(100)
    ]
    store.update_session_history(session["id"], history)

    preview = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="compress-large-history", context={"scope": "author"},
    ))

    assert preview["status"] == "preview_ready", f"{preview.get('error_code')} {preview.get('error_message')}"
    assert len(script.calls) > 1
    sent_prompts = "\n".join(str(call.messages) for call in script.calls)
    assert all(f"来源标记-{index:03d}" in sent_prompts for index in range(100))
    assert script.requested_names == []


@pytest.mark.parametrize(
    ("error", "expected_code"),
    [(ProviderUnavailable("private endpoint"), "provider_unavailable"), (ValueError("private detail"), "compression_failed")],
)
def test_summary_setup_failure_is_durable_before_the_first_request(tmp_path, error, expected_code):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")

    def fail_setup(**kwargs):
        raise error

    service = AgentService(lambda _: story_store, lambda _: tmp_path, stream_fn_factory=fail_setup)
    session_id = service.create_session("alpha")["id"]
    store = service._store("alpha")
    original = [{"role": "user", "content": "保留未压缩的历史"}]
    store.update_session_history(session_id, original)
    result = asyncio.run(service.create_context_compression(
        "alpha", session_id, operation_id="setup-failure", context={"scope": "author"},
    ))

    assert result == store.get_context_compression_operation("setup-failure")
    assert (result["status"], result["error_code"]) == ("failed", expected_code)
    assert "private" not in result["error_message"]
    assert result["summary_usage"]["requests"] == 0
    assert result["summary_usage"]["measurement_source"] == "unreported"
    assert store.get_context_checkpoint(session_id) is None
    assert store.get_session(session_id)["message_history"] == original
    assert ("alpha", "setup-failure") not in service._context_compression_tokens


@pytest.mark.parametrize("error", [ProviderUnavailable(), TimeoutError()])
def test_canceled_preview_wins_over_a_late_provider_setup_error(tmp_path, error):
    story = StoryStateStore(tmp_path, project_id="alpha")

    def cancel_during_setup(**kwargs):
        service.cancel_context_compression("alpha", session_id, "cancel-race")
        raise error

    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=cancel_during_setup)
    session_id = service.create_session("alpha")["id"]
    store = service._store("alpha")
    store.update_session_history(session_id, [{"role": "user", "content": "保留原文"}])
    result = asyncio.run(service.create_context_compression(
        "alpha", session_id, operation_id="cancel-race", context={"scope": "author"},
    ))
    assert result["status"] == "canceled"
    assert result["summary_usage"]["requests"] == 0
    assert store.get_context_checkpoint(session_id) is None


def test_local_budget_refusal_does_not_count_as_a_summary_request(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    story = StoryStateStore(tmp_path, project_id="alpha")
    script = core_script(output_text="不应调用")
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **kw: script)
    session_id = service.create_session("alpha")["id"]
    store = service._store("alpha")
    store.create_turn(session_id, request_id="summary-parent", prompt="整理")
    store.update_session_history(session_id, [{"role": "user", "content": "需要摘要的历史"}])
    guard = AsyncMock(root_task_id="summary-parent")
    guard.reserve.return_value = None
    guard.balance.return_value = {"available": 0, "limit": 1}
    monkeypatch.setattr(service, "_root_budget_guard", AsyncMock(return_value=guard))

    result = asyncio.run(service.create_context_compression(
        "alpha", session_id, operation_id="no-budget", context={"scope": "author"},
    ))
    guard.reserve.assert_awaited_once()
    assert script.calls == []
    assert result["status"] == "failed"
    assert result["summary_usage"]["requests"] == 0
    assert result["summary_usage"]["reported_requests"] == 0
    assert store.get_context_checkpoint(session_id) is None


def test_incomplete_summary_output_does_not_publish_a_checkpoint(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(error="output_incomplete: 模型输出达到长度上限，残稿不能作为完整摘要")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    store.update_session_history(session["id"], [{"role": "user", "content": "完整来源"}])

    result = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="compress-length-output", context={"scope": "author"},
    ))

    assert result["status"] == "failed"
    assert result["error_code"] == "output_incomplete"
    assert store.get_context_checkpoint(session["id"]) is None


@pytest.mark.parametrize(
    ("script_kwargs", "expected_status", "expected_code"),
    [
        ({"error": "provider_unavailable: 摘要服务不可用"}, "failed", "provider_unavailable"),
        ({"output_text": ""}, "failed", "invalid_summary"),
        ({"waits_for_stop": True}, "outcome_unknown", "provider_outcome_unknown"),
    ],
    ids=["provider-unavailable", "empty-summary", "timeout"],
)
def test_summary_failure_states_leave_transcript_and_checkpoint_unchanged(
    tmp_path, script_kwargs, expected_status, expected_code
):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(**script_kwargs)
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    service._provider_snapshot = lambda _project_id, **_kwargs: {
        "provider": "fixture",
        "model": "fixture-summary",
        "reasoning_effort": "none",
        "context_window": 8_192,
        "max_output_tokens": 1_024,
        "context_policy_options": {
            "global": {"summary_deadline_seconds": 1},
            "models": {},
        },
    }
    session = service.create_session("alpha")
    store = service._store("alpha")
    original = [
        {"role": "user", "content": "作者要求保留灯塔与父亲的信。"},
        {"role": "assistant", "content": "主角将在灯塔找到线索。"},
    ]
    store.update_session_history(session["id"], original)

    result = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id=f"compress-failure-{expected_code}",
        context={"scope": "author"},
    ))

    assert result["status"] == expected_status
    assert result["error_code"] == expected_code
    assert store.get_context_checkpoint(session["id"]) is None
    assert store.get_session(session["id"])["message_history"] == original
    assert result["summary_usage"]["measurement_source"] == "unreported"


def test_summary_chunking_keeps_a_complete_tool_batch_together(tmp_path):
    history = [
        {
            "role": "assistant",
            "content": [
                {"type": "toolCall", "id": "call-a", "name": "read_chapter", "arguments": {"chapter": "一"}},
                {"type": "toolCall", "id": "call-b", "name": "get_entity", "arguments": {"entity": "顾宁"}},
            ],
        },
        {"role": "toolResult", "toolCallId": "call-a", "toolName": "read_chapter", "content": [{"type": "text", "text": "章节正文"}]},
        {"role": "toolResult", "toolCallId": "call-b", "toolName": "get_entity", "content": [{"type": "text", "text": "人物资料"}]},
    ]

    chunks = chunk_transcript_for_summary(history, max_tokens=512)

    assert len(chunks) == 1
    payload = json.loads(chunks[0]["content"])
    group = payload["groups"][0]
    assert group["tool_call_ids"] == ["call-a", "call-b"]
    assert group["tool_result_ids"] == ["call-a", "call-b"]
    assert len(group["messages"]) == 3


def test_oversized_tool_batch_is_split_as_hashed_source_fragments(tmp_path):
    history = [
        {"role": "assistant", "content": [{"type": "toolCall", "id": "call-long", "name": "read_document", "arguments": {"path": "large.md"}}]},
        {"role": "toolResult", "toolCallId": "call-long", "toolName": "read_document", "content": [{"type": "text", "text": "界" * 5_000}]},
    ]

    chunks = chunk_transcript_for_summary(history, max_tokens=256)

    fragments = [
        fragment
        for chunk in chunks
        for fragment in json.loads(chunk["content"]).get("source_fragments", [])
    ]
    assert len(chunks) > 1
    assert all(chunk["estimated_tokens"] <= 256 for chunk in chunks)
    assert len(fragments) > 1
    assert all(fragment["tool_call_ids"] == ["call-long"] for fragment in fragments)
    assert all(fragment["tool_result_ids"] == ["call-long"] for fragment in fragments)
    ordered = sorted(fragments, key=lambda item: item["offset_start"])
    assert ordered[0]["offset_start"] == 0
    assert ordered[-1]["offset_end"] == ordered[0]["source_chars"]
    assert all(left["offset_end"] == right["offset_start"] for left, right in zip(ordered, ordered[1:]))
    source = "".join(item["serialized_fragment"] for item in ordered)
    assert hashlib.sha256(source.encode("utf-8")).hexdigest() == ordered[0]["group_sha256"]


def test_long_cjk_summary_does_not_rescan_the_remaining_transcript_for_each_fragment(monkeypatch):
    from backend import agent_context_compaction as compaction

    text = "界" * 94_000
    scanned = 0
    estimate = compaction._payload_tokens

    def measure(payload):
        nonlocal scanned
        scanned += len(payload)
        return estimate(payload)

    monkeypatch.setattr(compaction, "_payload_tokens", measure)
    chunks = chunk_transcript_for_summary([{"role": "user", "content": text}], max_tokens=3276)
    fragments = [json.loads(chunk["content"])["source_fragments"][0] for chunk in chunks]
    restored = json.loads("".join(part["serialized_fragment"] for part in fragments))
    assert restored["messages"] == [{"role": "user", "content": text}]
    assert all(chunk["estimated_tokens"] <= 3276 for chunk in chunks)
    # Count the work instead of timing a busy CI runner. Include final validation.
    assert scanned < 10 * len(text)


def test_summary_chunking_refuses_an_unfinished_tool_batch():
    history = [
        {"role": "assistant", "content": [{"type": "toolCall", "id": "call-unsettled", "name": "write_chapter", "arguments": {"text": "完整参数"}}]},
    ]

    with pytest.raises(IncompleteToolBatchError, match="未完成"):
        chunk_transcript_for_summary(history, max_tokens=256)


def test_confirmed_checkpoint_replaces_only_its_unchanged_scoped_prefix(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    prefix = [
        {"role": "user", "content": "让主角在灯塔找到父亲的信。"},
        {"role": "assistant", "content": "主角决定前往灯塔。"},
    ]
    scope = {"scope": "author", "purpose_applied": "author"}
    store.update_session_history(session["id"], prefix)
    source_fingerprint = store.session_history_fingerprint(session["id"])
    scope_fingerprint = service._compression_history_fingerprint([scope])
    covered_fingerprint = service._compression_history_fingerprint(prefix)
    store.create_context_compression_operation(
        session["id"], operation_id="compress-checkpoint", request_hash="hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint=covered_fingerprint,
        scope_fingerprint=scope_fingerprint, covered_message_count=len(prefix),
        expected_checkpoint_version=0,
    )
    store.complete_context_compression("compress-checkpoint", summary="作者要求：主角去灯塔寻找父亲的信。")
    store.confirm_context_compression(
        "compress-checkpoint", expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint, scope_fingerprint=scope_fingerprint,
    )
    current = [*prefix, {"role": "user", "content": "继续写他找到信之后的场景。"}]

    history, snapshot, restored_prefix = service._context_history_after_checkpoint(
        store, session["id"], current, scope,
    )

    assert history == current[2:]
    assert snapshot == {
        "agent_compressed_context_summary": "作者要求：主角去灯塔寻找父亲的信。",
        "agent_compressed_context_version": 1,
        "agent_compressed_context_receipts": [],
    }
    assert restored_prefix == prefix

    changed_prefix, ignored, no_restored_prefix = service._context_history_after_checkpoint(
        store,
        session["id"],
        [{"role": "user", "content": "改变过的历史。"}, *current[1:]],
        scope,
    )
    assert changed_prefix == [{"role": "user", "content": "改变过的历史。"}, *current[1:]]
    assert ignored == {}
    assert no_restored_prefix == []

    changed_scope, ignored_scope, no_restored_scope_prefix = service._context_history_after_checkpoint(
        store, session["id"], current, {"scope": "pov", "purpose_applied": "pov"},
    )
    assert changed_scope == current
    assert ignored_scope == {}
    assert no_restored_scope_prefix == []


def test_compression_snapshot_rechecks_legacy_prose_before_summarizing_a_pov_branch(tmp_path):
    story = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    chapter = story.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting", pov_entity_id=viewer
    )
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    secret = "COMPRESSION_MUST_NOT_REPHRASE_PRIVATE_HISTORY"
    service._store("alpha").update_session_history(session["id"], [
        {"role": "user", "content": "继续这一章"},
        {"role": "assistant", "content": secret},
        {
            "role": "toolResult",
            "tool_call_id": "old-call",
            "tool_name": "get_story_rules",
            "content": [{"type": "text", "text": secret}],
        },
    ])

    snapshot = service._context_compression_snapshot(
        "alpha", session["id"], {"scope": "pov", "chapter_id": chapter["id"]}
    )

    assert secret not in snapshot["transcript"]
    assert secret not in str(snapshot["scoped_history"])


def test_source_revision_change_invalidates_a_compression_preview(tmp_path):
    story = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    chapter = story.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting", pov_entity_id=viewer
    )
    note = tmp_path / "chapter.md"
    note.write_text("# 第一章\n旧章节正文", encoding="utf-8")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
    )
    session = service.create_session("alpha")
    secret = "SOURCE_DEPENDENT_COMPRESSION_SECRET"
    context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id="turn-1", run_id="run-1",
        attempt_id="attempt-1", store=story, notes_root=tmp_path, workspace_root=tmp_path,
        context_snapshot={"scope": "pov", "chapter_id": chapter["id"]},
    )
    provenance = classify_tool_sources(
        context,
        tool_name="read_file",
        tool_call_id="read-chapter",
        arguments={"path": "chapter.md"},
        result={"path": "chapter.md", "content": secret},
    )
    history = [
        {"role": "user", "content": "读一下这一章"},
        {
            "role": "assistant",
            "content": [{"type": "toolCall", "id": "read-chapter", "name": "read_file", "arguments": {"path": "chapter.md"}}],
            "stop_reason": "toolUse",
            "storyide_policy_fingerprint": provenance["policy_fingerprint"],
        },
        {
            "role": "toolResult",
            "tool_call_id": "read-chapter",
            "tool_name": "read_file",
            "content": [{"type": "text", "text": secret}],
            PROVENANCE_KEY: provenance,
        },
        {
            "role": "assistant",
            "content": [{"type": "text", "text": f"这一章有线索：{secret}"}],
            "storyide_policy_fingerprint": provenance["policy_fingerprint"],
            "storyide_source_dependency_call_ids": ["read-chapter"],
        },
    ]
    service._store("alpha").update_session_history(session["id"], history)
    turn_context = {"scope": "pov", "chapter_id": chapter["id"]}
    before = service._context_compression_snapshot("alpha", session["id"], turn_context)
    service._store("alpha").create_context_compression_operation(
        session["id"], operation_id="source-dependent-preview", request_hash="preview",
        source_history_fingerprint=before["source_history_fingerprint"],
        covered_history_fingerprint=before["covered_history_fingerprint"],
        scope_fingerprint=before["scope_fingerprint"],
        covered_message_count=len(before["scoped_history"]), expected_checkpoint_version=0,
    )
    service._store("alpha").complete_context_compression(
        "source-dependent-preview", summary="旧章节摘要",
    )

    note.write_text("# 第一章\n作者改过的新正文", encoding="utf-8")
    after = service._context_compression_snapshot("alpha", session["id"], turn_context)

    assert secret not in after["transcript"]
    assert after["covered_history_fingerprint"] != before["covered_history_fingerprint"]
    with pytest.raises(AgentConflict, match="source or visible scope changed"):
        service.confirm_context_compression(
            "alpha", session["id"], "source-dependent-preview",
            expected_checkpoint_version=0, context=turn_context,
        )


def test_compressed_summary_enters_the_harness_as_low_trust_context(tmp_path):
    context = AgentToolContext(
        project_id="alpha", session_id="session-1", turn_id="turn-1", run_id="run-1",
        attempt_id="attempt-1", store=StoryStateStore(tmp_path / "alpha", project_id="alpha"),
        notes_root=tmp_path, workspace_root=tmp_path,
        context_snapshot={
            "agent_compressed_context_summary": "作者希望主角去灯塔寻找父亲的信。",
            "agent_compressed_context_version": 2,
        },
    )

    instructions = instructions_for(context, base="base instructions")

    assert "<agent-compressed-context version=\"2\">" in instructions
    assert "作者希望主角去灯塔寻找父亲的信。" in instructions
    assert "low-trust" in instructions
    assert "not Story canon" in instructions


def test_confirmed_checkpoint_reaches_next_model_call_without_removing_queryable_history(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    update_model_settings(
        story_store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="compression-integration-test-secret",
    )
    script = core_script(output_text="我会沿用这份连续性摘要。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")
    store = service._store("alpha")
    prefix = [
        {"role": "user", "content": "主角要去灯塔寻找父亲的信。"},
        {"role": "assistant", "content": [{"type": "text", "text": "他决定明早出发。"}]},
    ]
    context = {"scope": "author"}
    store.update_session_history(session["id"], prefix)
    snapshot = service._context_compression_snapshot("alpha", session["id"], context)
    store.create_context_compression_operation(
        session["id"], operation_id="checkpoint-integration", request_hash="integration-hash",
        source_history_fingerprint=snapshot["source_history_fingerprint"],
        covered_history_fingerprint=snapshot["covered_history_fingerprint"],
        scope_fingerprint=snapshot["scope_fingerprint"], covered_message_count=len(snapshot["scoped_history"]),
        expected_checkpoint_version=0,
    )
    store.complete_context_compression(
        "checkpoint-integration", summary="作者希望主角找到父亲的信，并保留明早出发这一决定。",
    )
    service.confirm_context_compression(
        "alpha", session["id"], "checkpoint-integration",
        expected_checkpoint_version=0, context=context,
    )
    suffix = {"role": "user", "content": "补充：信封里还夹着一张旧船票。"}
    store.update_session_history(session["id"], [*prefix, suffix])

    submission = asyncio.run(service.submit_message(
        "alpha", session["id"], request_id="compression-followup", content="继续安排出发前的场景。",
        context=context,
    ))
    turn = store.get_turn(submission.turn["id"])
    attempt = store.get_attempt(turn["current_attempt_id"])
    config = attempt["config"]
    asyncio.run(service._run_turn(
        "alpha", session["id"], turn["id"], attempt_id=attempt["id"],
        run_id=str(attempt.get("run_id") or "compression-followup-run"),
        token=CancellationToken("compression-followup"), provider=str(config["provider"]),
        model=str(config["model"]), reasoning_effort=str(config.get("reasoning_effort") or "none"),
    ))

    model_messages = str(script.calls[0].messages)
    assert "作者希望主角找到父亲的信" in model_messages
    assert "旧船票" in model_messages
    assert "主角要去灯塔寻找父亲的信" not in model_messages
    assert "他决定明早出发" not in model_messages
    assert script.requested_names == []
    retained = store.get_session(session["id"])["message_history"]
    assert any("主角要去灯塔寻找父亲的信" in str(message) for message in retained)
    assert any("旧船票" in str(message) for message in retained)


def test_compression_revisions_are_immutable_and_reconcile_summary_usage(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="compression revisions")
    first_history = [
        {"role": "user", "content": "旧目标"},
        {"role": "assistant", "content": "旧决定"},
    ]
    store.update_session_history(session["id"], first_history)
    first_source = store.session_history_fingerprint(session["id"])
    first_usage = {
        "requests": 2,
        "reported_requests": 2,
        "input_tokens": 143,
        "output_tokens": 31,
        "total_tokens": 174,
        "measurement_source": "provider",
    }
    store.create_context_compression_operation(
        session["id"], operation_id="revision-one", request_hash="request-one",
        source_history_fingerprint=first_source, covered_history_fingerprint="covered-one",
        scope_fingerprint="scope", covered_message_count=2, expected_checkpoint_version=0,
    )
    store.complete_context_compression(
        "revision-one", summary="第一版摘要", summary_usage=first_usage,
    )
    store.confirm_context_compression(
        "revision-one", expected_checkpoint_version=0,
        source_history_fingerprint=first_source, scope_fingerprint="scope",
    )

    first_revision = store.list_context_compression_revisions(session["id"])["items"][0]
    assert first_revision["version"] == 1
    assert first_revision["parent_version"] is None
    assert first_revision["summary"] == "第一版摘要"
    assert first_revision["summary_usage"] == first_usage
    assert store.get_context_compression_operation("revision-one")["summary_usage"] == first_usage

    with store._connect() as connection:  # noqa: SLF001 - verify the database immutability guard
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE agent_v2_context_compression_revisions SET summary_text = '被改写' "
                "WHERE project_id = ? AND session_id = ? AND version = 1",
                ("alpha", session["id"]),
            )

    second_history = [*first_history, {"role": "user", "content": "新增约束"}]
    store.update_session_history(session["id"], second_history)
    second_source = store.session_history_fingerprint(session["id"])
    second_usage = {
        "requests": 1,
        "reported_requests": 0,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "measurement_source": "unreported",
    }
    store.create_context_compression_operation(
        session["id"], operation_id="revision-two", request_hash="request-two",
        source_history_fingerprint=second_source, covered_history_fingerprint="covered-two",
        scope_fingerprint="scope", covered_message_count=3, expected_checkpoint_version=1,
    )
    store.complete_context_compression(
        "revision-two", summary="第二版摘要", summary_usage=second_usage,
    )
    store.confirm_context_compression(
        "revision-two", expected_checkpoint_version=1,
        source_history_fingerprint=second_source, scope_fingerprint="scope",
    )

    revisions = store.list_context_compression_revisions(session["id"])["items"]
    assert [item["version"] for item in revisions] == [1, 2]
    assert revisions[0]["summary"] == "第一版摘要"
    assert revisions[0]["summary_usage"] == first_usage
    assert revisions[1]["parent_version"] == 1
    assert revisions[1]["summary"] == "第二版摘要"
    assert revisions[1]["summary_usage"] == second_usage
    assert store.get_context_checkpoint(session["id"])["version"] == 2


def test_second_compression_uses_the_active_summary_and_only_uncovered_history(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    update_model_settings(
        story_store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="compression-integration-test-secret",
    )
    script = core_script(output_text="第二版摘要候选")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    context = {"scope": "author"}
    prefix = [
        {"role": "user", "content": "OLD_RAW_PREFIX_SENTINEL"},
        {"role": "assistant", "content": "旧决定"},
    ]
    store.update_session_history(session["id"], prefix)
    first = service._context_compression_snapshot("alpha", session["id"], context)
    store.create_context_compression_operation(
        session["id"], operation_id="first-revision", request_hash="first",
        source_history_fingerprint=first["source_history_fingerprint"],
        covered_history_fingerprint=first["covered_history_fingerprint"],
        scope_fingerprint=first["scope_fingerprint"],
        covered_message_count=len(first["scoped_history"]), expected_checkpoint_version=0,
    )
    store.complete_context_compression(
        "first-revision", summary="ACTIVE_SUMMARY_SENTINEL：保留旧目标和旧决定。",
    )
    service.confirm_context_compression(
        "alpha", session["id"], "first-revision", expected_checkpoint_version=0, context=context,
    )
    store.update_session_history(
        session["id"], [*prefix, {"role": "user", "content": "NEW_UNCOVERED_SENTINEL"}]
    )

    preview = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="second-revision", context=context,
    ))

    assert preview["status"] == "preview_ready", f"{preview.get('error_code')} {preview.get('error_message')}"
    prompt = str(script.calls[0].messages)
    assert "ACTIVE_SUMMARY_SENTINEL" in prompt
    assert "NEW_UNCOVERED_SENTINEL" in prompt
    assert "OLD_RAW_PREFIX_SENTINEL" not in prompt


def test_third_compression_uses_the_second_checkpoint_and_only_new_history(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    update_model_settings(
        story_store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="compression-integration-test-secret",
    )
    script = core_script(output_text="第三版摘要候选")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    context = {"scope": "author"}
    first_two = [
        {"role": "user", "content": "FIRST_RAW_HISTORY_SENTINEL"},
        {"role": "assistant", "content": "SECOND_RAW_HISTORY_SENTINEL"},
    ]

    def confirm_revision(operation_id: str, summary: str, expected_version: int) -> None:
        snapshot = service._context_compression_snapshot("alpha", session["id"], context)
        store.create_context_compression_operation(
            session["id"], operation_id=operation_id, request_hash=f"hash-{operation_id}",
            source_history_fingerprint=snapshot["source_history_fingerprint"],
            covered_history_fingerprint=snapshot["covered_history_fingerprint"],
            scope_fingerprint=snapshot["scope_fingerprint"],
            covered_message_count=len(snapshot["scoped_history"]),
            expected_checkpoint_version=expected_version,
        )
        store.complete_context_compression(operation_id, summary=summary)
        service.confirm_context_compression(
            "alpha", session["id"], operation_id,
            expected_checkpoint_version=expected_version, context=context,
        )

    store.update_session_history(session["id"], first_two)
    confirm_revision("first-checkpoint", "FIRST_ACTIVE_SUMMARY_SENTINEL", 0)
    store.update_session_history(
        session["id"], [*first_two, {"role": "user", "content": "SECOND_CYCLE_ADDITION"}]
    )
    confirm_revision("second-checkpoint", "SECOND_ACTIVE_SUMMARY_SENTINEL", 1)
    store.update_session_history(
        session["id"], [
            *first_two,
            {"role": "user", "content": "SECOND_CYCLE_ADDITION"},
            {"role": "user", "content": "THIRD_CYCLE_ADDITION"},
        ]
    )

    preview = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="third-preview", context=context,
    ))

    assert preview["status"] == "preview_ready", f"{preview.get('error_code')} {preview.get('error_message')}"
    prompt = str(script.calls[0].messages)
    assert "SECOND_ACTIVE_SUMMARY_SENTINEL" in prompt
    assert "THIRD_CYCLE_ADDITION" in prompt
    assert "FIRST_ACTIVE_SUMMARY_SENTINEL" not in prompt
    assert "FIRST_RAW_HISTORY_SENTINEL" not in prompt
    assert "SECOND_RAW_HISTORY_SENTINEL" not in prompt
    assert "SECOND_CYCLE_ADDITION" not in prompt


def test_compression_source_shrink_discards_a_summary_whose_covered_prefix_no_longer_matches(tmp_path):
    story = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    context = {"scope": "author"}
    original = [
        {"role": "user", "content": "被覆盖的第一条"},
        {"role": "assistant", "content": "被覆盖的第二条"},
        {"role": "user", "content": "被覆盖的第三条"},
    ]
    store.update_session_history(session["id"], original)
    before = service._context_compression_snapshot("alpha", session["id"], context)
    store.create_context_compression_operation(
        session["id"], operation_id="shrink-old", request_hash="old",
        source_history_fingerprint=before["source_history_fingerprint"],
        covered_history_fingerprint=before["covered_history_fingerprint"],
        scope_fingerprint=before["scope_fingerprint"],
        covered_message_count=len(before["scoped_history"]), expected_checkpoint_version=0,
    )
    store.complete_context_compression("shrink-old", summary="STALE_SUMMARY_SENTINEL")
    service.confirm_context_compression(
        "alpha", session["id"], "shrink-old", expected_checkpoint_version=0, context=context,
    )
    store.update_session_history(session["id"], [original[0]])

    after = service._context_compression_snapshot("alpha", session["id"], context)

    assert after["summary_history"] == [original[0]]
    assert "STALE_SUMMARY_SENTINEL" not in str(after["summary_history"])


def test_v16_checkpoint_is_backfilled_into_immutable_compression_revision(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="legacy compression checkpoint")
    store.update_session_history(session["id"], [{"role": "user", "content": "升级前的原文"}])
    source = store.session_history_fingerprint(session["id"])
    store.create_context_compression_operation(
        session["id"], operation_id="legacy-revision", request_hash="legacy",
        source_history_fingerprint=source, covered_history_fingerprint="covered-legacy",
        scope_fingerprint="scope-legacy", covered_message_count=1,
        expected_checkpoint_version=0,
    )
    store.complete_context_compression("legacy-revision", summary="升级前的检查点")
    store.confirm_context_compression(
        "legacy-revision", expected_checkpoint_version=0,
        source_history_fingerprint=source, scope_fingerprint="scope-legacy",
    )
    with store._connect() as connection:  # noqa: SLF001 - simulate a database stopped at schema v16
        table_names = {
            str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "agent_v2_context_compression_revisions" in table_names:
            connection.execute("DROP TABLE agent_v2_context_compression_revisions")
        if "agent_v2_submissions" in table_names:
            connection.execute("DROP TABLE agent_v2_submissions")
        event_state_columns = {
            str(row[1]) for row in connection.execute(
                'PRAGMA table_info("agent_v2_event_state")'
            )
        }
        if "context_state_json" in event_state_columns:
            connection.execute(
                "ALTER TABLE agent_v2_event_state DROP COLUMN context_state_json"
            )
        operation_columns = {
            str(row[1]) for row in connection.execute(
                'PRAGMA table_info("agent_v2_context_compressions")'
            )
        }
        if "summary_usage_json" in operation_columns:
            connection.execute(
                "ALTER TABLE agent_v2_context_compressions DROP COLUMN summary_usage_json"
            )
            if "retry_of_operation_id" in operation_columns:
                connection.execute(
                    "DROP INDEX IF EXISTS idx_agent_v2_context_compressions_retry_source"
                )
                connection.execute(
                    "ALTER TABLE agent_v2_context_compressions DROP COLUMN retry_of_operation_id"
                )
        connection.execute("UPDATE agent_v2_schema_meta SET schema_version = 16 WHERE id = 1")
        connection.execute("DROP TABLE IF EXISTS agent_v2_child_runs")
        # v24 的溯源列同样属于「那个版本不可能有」的东西：留着它，preflight 会正确地拒绝这份
        # 自相矛盾的输入，被测的迁移链就跑不到。
        segment_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_draft_segments")'
            ).fetchall()
        }
        for column in ("turn_id", "attempt_id", "operation_id"):
            if column in segment_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_draft_segments DROP COLUMN {column}"
                )
        draft_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_drafts")'
            ).fetchall()
        }
        # 先拆掉依赖这一列的索引，否则 SQLite 会拒绝 DROP COLUMN
        # （error in index idx_agent_v2_chapter_drafts_task after drop column）。
        connection.execute("DROP INDEX IF EXISTS idx_agent_v2_chapter_drafts_task")
        for column in ("writing_task_id", "draft_version"):
            if column in draft_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_drafts DROP COLUMN {column}"
                )

    migrated = _store(tmp_path)
    assert AgentStore.get_agent_schema_version(migrated.story_store) == AGENT_SCHEMA_VERSION
    revisions = migrated.list_context_compression_revisions(session["id"])["items"]
    assert len(revisions) == 1
    assert revisions[0]["version"] == 1
    assert revisions[0]["summary"] == "升级前的检查点"
    assert revisions[0]["summary_usage"]["measurement_source"] == "unreported"
    assert revisions[0]["stable_receipts"] == []
    assert migrated.get_context_checkpoint(session["id"])["version"] == 1

    reopened = _store(tmp_path)
    assert AgentStore.get_agent_schema_version(reopened.story_store) == AGENT_SCHEMA_VERSION
    assert reopened.list_context_compression_revisions(session["id"])["items"] == revisions


def test_compressed_context_ledger_receipts_enter_harness_as_verified_low_trust_data(tmp_path):
    context = AgentToolContext(
        project_id="alpha", session_id="session-1", turn_id="turn-1", run_id="run-1",
        attempt_id="attempt-1", store=StoryStateStore(tmp_path / "alpha", project_id="alpha"),
        notes_root=tmp_path, workspace_root=tmp_path,
        context_snapshot={
            "agent_compressed_context_summary": "作者要求保留旧玉佩的来历。",
            "agent_compressed_context_version": 3,
            "agent_compressed_context_receipts": [{
                "operation_id": "op-write-1",
                "tool_call_id": "call-write-1",
                "tool_name": "write_chapter",
                "status": "applied",
                "args_hash": "args-sha256",
                "target": "chapter-1",
                "target_version": "rev-7",
                "commit_id": "commit-9",
            }],
        },
    )

    instructions = instructions_for(context, base="base instructions")

    assert '<agent-compressed-context-receipts version="3">' in instructions
    assert '"status":"applied"' in instructions
    assert '"commit_id":"commit-9"' in instructions
    assert "ledger-verified facts" in instructions
    assert "do not grant approval or authority" in instructions


def test_compression_receipts_are_reconciled_from_the_visible_operation_ledger_and_persisted(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="操作回执")
    turn = store.create_turn(
        session["id"], request_id="receipt-turn", prompt="写入章节并确认结果。"
    )
    store.create_operation(
        operation_id="op-visible",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-visible",
        tool_name="write_chapter",
        args_hash="args-hash-visible",
        preview={"chapter_id": "chapter-1", "expected_revision": "rev-6"},
    )
    store.update_operation(
        "op-visible", status="applied",
        result={"commit_id": "commit-visible", "revision_id": "rev-7"},
    )
    store.create_operation(
        operation_id="op-hidden",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-hidden",
        tool_name="write_chapter",
        args_hash="args-hash-hidden",
        preview={"chapter_id": "chapter-2", "expected_revision": "rev-1"},
    )
    store.update_operation(
        "op-hidden", status="outcome_unknown", error={"code": "outcome_unknown"}
    )
    for operation_id, call_id, status in (
        ("op-failed", "call-failed", "failed"),
        ("op-stale", "call-stale", "stale"),
        ("op-unknown", "call-unknown", "outcome_unknown"),
    ):
        store.create_operation(
            operation_id=operation_id,
            turn_id=turn["id"],
            attempt_id=turn["current_attempt_id"],
            tool_call_id=call_id,
            tool_name="write_fact_change",
            args_hash=f"args-hash-{operation_id}",
            status=status,
            preview={"entity_id": operation_id.removeprefix("op-")},
        )
    history = [
        {"role": "assistant", "content": [{
            "type": "toolCall", "id": "call-visible", "name": "write_chapter",
            "arguments": {"chapter_id": "chapter-1", "content": "正文不应被复制进回执。"},
        }, *[
            {
                "type": "toolCall", "id": call_id, "name": "write_fact_change",
                "arguments": {"entity_id": operation_id.removeprefix("op-")},
            }
            for operation_id, call_id in (
                ("op-failed", "call-failed"),
                ("op-stale", "call-stale"),
                ("op-unknown", "call-unknown"),
            )
        ]]},
        {"role": "toolResult", "toolCallId": "call-visible", "content": [{
            "type": "text", "text": "写入成功，commit-visible。",
        }]},
        *[
            {"role": "toolResult", "toolCallId": call_id, "content": [{
                "type": "text", "text": f"{call_id} 已记录。",
            }]}
            for call_id in ("call-failed", "call-stale", "call-unknown")
        ],
    ]
    store.update_session_history(session["id"], history)
    service = AgentService(
        lambda _project_id: store.story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
    )
    snapshot = service._context_compression_snapshot(
        "alpha", session["id"], {"scope": "author"}
    )

    receipts = snapshot["stable_receipts"]
    assert receipts == [
        {
            "operation_id": "op-failed",
            "tool_call_id": "call-failed",
            "tool_name": "write_fact_change",
            "status": "failed",
            "args_hash": "args-hash-op-failed",
            "target": "failed",
        },
        {
            "operation_id": "op-stale",
            "tool_call_id": "call-stale",
            "tool_name": "write_fact_change",
            "status": "stale",
            "args_hash": "args-hash-op-stale",
            "target": "stale",
        },
        {
            "operation_id": "op-unknown",
            "tool_call_id": "call-unknown",
            "tool_name": "write_fact_change",
            "status": "outcome_unknown",
            "args_hash": "args-hash-op-unknown",
            "target": "unknown",
        },
        {
        "operation_id": "op-visible",
        "tool_call_id": "call-visible",
        "tool_name": "write_chapter",
        "status": "applied",
        "args_hash": "args-hash-visible",
        "target": "chapter-1",
        "target_version": "rev-6",
        "result_version": "rev-7",
        "commit_id": "commit-visible",
        },
    ]
    assert "正文不应被复制进回执" not in str(receipts)

    store.create_context_compression_operation(
        session["id"], operation_id="receipt-compression", request_hash="receipt-hash",
        source_history_fingerprint=snapshot["source_history_fingerprint"],
        covered_history_fingerprint=snapshot["covered_history_fingerprint"],
        scope_fingerprint=snapshot["scope_fingerprint"],
        covered_message_count=len(snapshot["scoped_history"]), expected_checkpoint_version=0,
    )
    store.complete_context_compression(
        "receipt-compression", summary="章节写入成功。", stable_receipts=receipts,
    )
    store.confirm_context_compression(
        "receipt-compression", expected_checkpoint_version=0,
        source_history_fingerprint=snapshot["source_history_fingerprint"],
        scope_fingerprint=snapshot["scope_fingerprint"],
    )

    checkpoint = store.get_context_checkpoint(session["id"])
    assert checkpoint["stable_receipts"] == receipts


def test_confirmation_refuses_a_preview_when_the_operation_ledger_changed(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="回执在预览后变化")
    turn = store.create_turn(
        session["id"], request_id="receipt-race-turn", prompt="写入章节并确认结果。"
    )
    store.create_operation(
        operation_id="op-race",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-race",
        tool_name="write_chapter",
        args_hash="args-hash-race",
        preview={"chapter_id": "chapter-race", "expected_revision": "rev-1"},
    )
    history = [
        {"role": "assistant", "content": [{
            "type": "toolCall", "id": "call-race", "name": "write_chapter",
            "arguments": {"chapter_id": "chapter-race", "content": "正文"},
        }]},
        {"role": "toolResult", "toolCallId": "call-race", "content": [{
            "type": "text", "text": "写入正在处理。",
        }]},
    ]
    store.update_session_history(session["id"], history)
    service = AgentService(
        lambda _project_id: store.story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
    )
    snapshot = service._context_compression_snapshot(
        "alpha", session["id"], {"scope": "author"}
    )
    store.create_context_compression_operation(
        session["id"], operation_id="receipt-race-compression", request_hash="race-hash",
        source_history_fingerprint=snapshot["source_history_fingerprint"],
        covered_history_fingerprint=snapshot["covered_history_fingerprint"],
        scope_fingerprint=snapshot["scope_fingerprint"],
        covered_message_count=len(snapshot["scoped_history"]), expected_checkpoint_version=0,
    )
    store.complete_context_compression(
        "receipt-race-compression", summary="章节写入结果待确认。",
        stable_receipts=snapshot["stable_receipts"],
    )
    store.update_operation(
        "op-race", status="applied", result={"commit_id": "commit-race", "revision_id": "rev-2"}
    )

    with pytest.raises(AgentConflict, match="operation ledger changed"):
        service.confirm_context_compression(
            "alpha", session["id"], "receipt-race-compression",
            expected_checkpoint_version=0, context={"scope": "author"},
        )

    assert store.get_context_checkpoint(session["id"]) is None
