"""AW06 regressions for retries after a durable side effect."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from pydantic import BaseModel

from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    message_to_json,
)
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_runtime.checkpoint import as_record, checkpoint_from_pause
from backend.agent_service import AgentService
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import (
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    _tool_args_hash,
    build_story_tool_registry,
    operation_identity,
)
from backend.story_state import StoryStateStore
from core_script import core_script


class _CreateArgs(BaseModel):
    name: str
    summary: str


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _create_registry(created: list[dict]) -> AgentToolRegistry:
    async def create(_context, args):
        created.append(args.model_dump())
        return {"created": args.model_dump()}

    return AgentToolRegistry(
        [
            ToolDefinition(
                name="create_record",
                description="Create an author record.",
                args_model=_CreateArgs,
                category="story.write",
                access="mutate",
                requires_approval=True,
                handler=create,
            )
        ]
    )


def _context(story, journal, session, turn, attempt, *, worker_id="worker"):
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=None,
        workspace_root=None,
        authorization_mode="full",
        operation_journal=journal,
        worker_id=worker_id,
        lease_token=attempt["lease_token"],
        lease_is_valid=lambda: journal.is_attempt_lease_valid(
            attempt["id"], worker_id=worker_id, lease_token=attempt["lease_token"]
        ),
    )


def test_changed_provider_call_id_does_not_repeat_an_applied_create(tmp_path):
    """A new model call ID cannot make the same exact create intent safe to replay."""
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="changed-call-id", prompt="创建资料")
    first_attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first_attempt is not None
    created: list[dict] = []
    registry = _create_registry(created)
    args = {"name": "顾宁", "summary": "第一次创建"}

    first_result = _run(
        run_gateway_tool(registry, _context(story, journal, session, turn, first_attempt),
                         name="create_record", tool_call_id="provider-call-A", args=args)
    )
    assert first_result["details"]["kind"] == "ok"
    journal.finalize_terminal(
        attempt_id=first_attempt["id"], status="failed", error_code="provider_unavailable",
        error_message="模型服务不可用", worker_id="worker", lease_token=first_attempt["lease_token"],
    )

    retry_attempt = journal.create_retry_attempt(turn["id"])
    retry_claim = journal.claim_attempt(retry_attempt["id"], worker_id="retry-worker")
    assert retry_claim is not None
    retry_context = _context(story, journal, session, turn, retry_claim, worker_id="retry-worker")
    replayed = _run(
        run_gateway_tool(registry, retry_context, name="create_record",
                         tool_call_id="provider-call-B", args=args)
    )

    assert replayed["content"] == first_result["content"]
    assert created == [args], "the changed call ID must replay the durable receipt, not invoke create again"


def test_same_tool_name_with_a_different_exact_create_intent_is_not_merged(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="distinct-intents", prompt="创建两条资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    created: list[dict] = []
    registry = _create_registry(created)
    context = _context(story, journal, session, turn, attempt)

    _run(run_gateway_tool(registry, context, name="create_record", tool_call_id="call-first",
                          args={"name": "顾宁", "summary": "第一种设定"}))
    _run(run_gateway_tool(registry, context, name="create_record", tool_call_id="call-second",
                          args={"name": "顾宁", "summary": "另一种设定"}))

    assert created == [
        {"name": "顾宁", "summary": "第一种设定"},
        {"name": "顾宁", "summary": "另一种设定"},
    ]


def test_retry_without_durable_continuation_requires_reconciliation(tmp_path):
    """Old failed attempts with applied effects but no trustworthy transcript are not safe retries."""
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="legacy-effect", prompt="创建资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    journal.create_operation(
        operation_id="legacy-applied-create", turn_id=turn["id"], attempt_id=attempt["id"],
        tool_call_id="old-call", tool_name="create_record", args_hash="exact-args",
        status="applied", preview={"intent": "legacy create"},
    )
    journal.finalize_terminal(
        attempt_id=attempt["id"], status="failed", error_code="provider_unavailable",
        error_message="模型服务不可用", worker_id="worker", lease_token=attempt["lease_token"],
    )
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)

    with pytest.raises(AgentConflict, match="retry_requires_reconciliation"):
        _run(service.retry("alpha", session["id"], turn["id"]))

    assert journal.get_turn(turn["id"])["status"] == "failed"


def test_legacy_applied_result_without_checkpoint_is_not_resubmitted(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="legacy-applied", prompt="创建资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    args = {"name": "顾宁", "summary": "已经落地"}
    call = ToolCall(id="legacy-call", name="create_record", arguments=args)
    operation = journal.create_operation(
        operation_id="legacy-applied-operation",
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id=call.id,
        tool_name=call.name,
        args_hash=_tool_args_hash(args),
        status="planned",
    )
    journal.update_operation(
        operation["operation_id"],
        status="applied",
        result={"created": {"name": "顾宁", "summary": "已经落地"}},
        attempt_id=attempt["id"],
        worker_id="worker",
        lease_token=attempt["lease_token"],
        expected_statuses=("planned",),
    )
    history = [
        message_to_json(UserMessage(content="创建资料")),
        message_to_json(AssistantMessage(content=[call], stop_reason=StopReason.TOOL_USE)),
        message_to_json(
            ToolResultMessage(
                tool_call_id=call.id,
                tool_name=call.name,
                content=[TextContent(text='{"created":{"name":"顾宁","summary":"已经落地"}}')],
            )
        ),
    ]
    journal.finalize_terminal(
        attempt_id=attempt["id"],
        status="failed",
        error_code="provider_unavailable",
        worker_id="worker",
        lease_token=attempt["lease_token"],
        result_history=history,
    )
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None

    with pytest.raises(AgentConflict, match="retry_requires_reconciliation"):
        _run(service.retry("alpha", session["id"], turn["id"]))


def test_reconciled_applied_write_stays_blocked_from_retry(tmp_path, monkeypatch):
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="reconciled-applied", prompt="写文件")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    journal.create_operation(
        operation_id="unknown-write-proven-applied", turn_id=turn["id"], attempt_id=attempt["id"],
        tool_call_id="write-call", tool_name="write_file", args_hash="args-hash", status="outcome_unknown",
        preview={"before_hash": "before", "after_hash": "after"},
    )
    journal.reconcile_operation(
        "unknown-write-proven-applied", decision="applied", current_hash="after",
        result={"path": "draft.md", "content": "已写入"},
    )
    journal.finalize_terminal(
        attempt_id=attempt["id"], status="outcome_unknown", error_code="outcome_unknown",
        error_message="结果未知", worker_id="worker", lease_token=attempt["lease_token"],
    )
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    monkeypatch.setattr(service, "_schedule_turn", lambda *_args, **_kwargs: None)

    with pytest.raises(AgentConflict, match="retry_requires_reconciliation"):
        _run(service.retry("alpha", session["id"], turn["id"]))


def test_reconciled_not_applied_write_uses_a_new_attempt_operation(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    target = notes / "draft.md"
    target.write_text("before", encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="reconciled-not-applied", prompt="改写草稿")
    first = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    registry = build_story_tool_registry()
    args = {"path": "draft.md", "content": "after"}
    original_context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id=turn["id"], run_id=first["run_id"],
        attempt_id=first["id"], store=story, notes_root=notes, workspace_root=notes,
        authorization_mode="full", operation_journal=journal, worker_id="worker",
        lease_token=first["lease_token"],
    )
    operation_id = operation_identity(
        session_id=session["id"], turn_id=turn["id"], tool_call_id="same-tool-call", args=args,
    )
    preview = registry.preview_call("write_file", original_context, args, operation_id=operation_id)
    journal.create_operation(
        operation_id=operation_id, turn_id=turn["id"], attempt_id=first["id"],
        tool_call_id="same-tool-call", tool_name="write_file", args_hash=_tool_args_hash(args),
        status="outcome_unknown", preview=preview,
    )
    journal.reconcile_operation(
        operation_id, decision="not_applied", current_hash=preview["before_hash"],
    )
    journal.finalize_terminal(
        attempt_id=first["id"], status="outcome_unknown", error_code="outcome_unknown",
        error_message="结果未知", worker_id="worker", lease_token=first["lease_token"],
    )
    retry = journal.create_retry_attempt(turn["id"])
    claimed = journal.claim_attempt(retry["id"], worker_id="retry-worker")
    assert claimed is not None
    context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id=turn["id"], run_id=claimed["run_id"],
        attempt_id=claimed["id"], store=story, notes_root=notes, workspace_root=notes,
        authorization_mode="full", operation_journal=journal, worker_id="retry-worker",
        lease_token=claimed["lease_token"],
        lease_is_valid=lambda: journal.is_attempt_lease_valid(
            claimed["id"], worker_id="retry-worker", lease_token=claimed["lease_token"]
        ),
    )

    result = _run(
        run_gateway_tool(registry, context, name="write_file", tool_call_id="same-tool-call", args=args)
    )

    assert result
    assert target.read_text(encoding="utf-8") == "after"
    assert [row["status"] for row in journal.list_operations(turn["id"])] == ["reconciled", "applied"]


def test_failed_continuation_checkpoint_keeps_the_settled_batch_without_terminal_error(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="checkpoint-failure", prompt="创建资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    call = ToolCall(
        id="settled-call",
        name="create_record",
        arguments={"name": "顾宁", "summary": "已落地"},
    )
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)

    checkpoint = service._failed_continuation_checkpoint(
        registry=_create_registry([]),
        context=replace(
            _context(story, journal, session, turn, attempt),
            notes_root=tmp_path,
            workspace_root=tmp_path,
        ),
        run_id=attempt["run_id"],
        messages=[
            UserMessage(content="创建资料"),
            AssistantMessage(content=[call], stop_reason=StopReason.TOOL_USE),
            ToolResultMessage(
                tool_call_id=call.id,
                tool_name=call.name,
                content=[TextContent(text='{"created":{"name":"顾宁"}}')],
            ),
            AssistantMessage(
                content=[], stop_reason=StopReason.ERROR,
                error_message="provider_unavailable: injected outage",
            ),
        ],
        outcome_status="failed",
    )

    assert checkpoint is not None
    assert checkpoint["outcome_status"] == "failed"
    payload_messages = checkpoint["payload"]["messages"]
    assert payload_messages[-1]["role"] == "toolResult"
    assert all(
        not (message.get("role") == "assistant" and message.get("stop_reason") == "error")
        for message in payload_messages
    )
    journal.finalize_terminal(
        attempt_id=attempt["id"],
        status="failed",
        error_code="provider_unavailable",
        error_message="模型服务不可用",
        worker_id="worker",
        lease_token=attempt["lease_token"],
        result_history=[message_to_json(item) for item in [
            UserMessage(content="创建资料"),
            AssistantMessage(content=[call], stop_reason=StopReason.TOOL_USE),
            ToolResultMessage(
                tool_call_id=call.id,
                tool_name=call.name,
                content=[TextContent(text='{"created":{"name":"顾宁"}}')],
            ),
        ]],
        checkpoint=checkpoint,
    )
    saved = journal.load_checkpoint_record(turn["id"])
    assert saved is not None and saved["outcome_status"] == "failed"


def test_service_retry_continues_saved_transcript_without_resubmitting_prompt(tmp_path, monkeypatch):
    """A saved applied result becomes the retry input exactly once, followed by a new provider turn."""
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    prompt = "创建顾宁的资料"
    turn = journal.create_turn(
        session["id"], request_id="saved-continuation", prompt=prompt,
        context={"context_version": 2, "knowledge_mode": "author", "work_scope": "project"},
    )
    first = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    args = {"kind": "character", "name": "顾宁", "summary": "已落地的人物"}
    entity = story.create_entity(kind="character", name="顾宁", summary="已落地的人物")
    result = {"entity_id": entity["id"], "status": "committed"}
    journal.create_operation(
        operation_id="saved-applied-operation", turn_id=turn["id"], attempt_id=first["id"],
        tool_call_id="original-provider-call", tool_name="stage_entity_change",
        args_hash=_tool_args_hash(args),
        status="planned",
    )
    journal.update_operation(
        "saved-applied-operation", status="applied", result=result,
        attempt_id=first["id"], worker_id="worker", lease_token=first["lease_token"],
        expected_statuses=("planned",),
    )
    history = [
        message_to_json(UserMessage(content=prompt)),
        message_to_json(
            AssistantMessage(
                content=[ToolCall(id="original-provider-call", name="stage_entity_change", arguments=args)],
                stop_reason=StopReason.TOOL_USE,
            )
        ),
        message_to_json(
            ToolResultMessage(
                tool_call_id="original-provider-call",
                tool_name="stage_entity_change",
                content=[TextContent(text='{"entity_id":"saved","status":"committed"}')],
            )
        ),
        message_to_json(
            AssistantMessage(
                content=[], stop_reason=StopReason.ERROR,
                error_message="provider_unavailable: injected outage",
            )
        ),
    ]
    checkpoint = as_record(
        checkpoint_from_pause(
            run_id=first["run_id"],
            tool_calls=[ToolCall(id="original-provider-call", name="stage_entity_change", arguments=args)],
            executed_tool_call_ids=["original-provider-call"],
            transcript=[
                UserMessage(content=prompt),
                AssistantMessage(
                    content=[ToolCall(id="original-provider-call", name="stage_entity_change", arguments=args)],
                    stop_reason=StopReason.TOOL_USE,
                ),
                ToolResultMessage(
                    tool_call_id="original-provider-call",
                    tool_name="stage_entity_change",
                    content=[TextContent(text='{"entity_id":"saved","status":"committed"}')],
                ),
            ],
            context=_context(story, journal, session, turn, first),
            outcome_status="failed",
        )
    )
    journal.finalize_terminal(
        attempt_id=first["id"], status="failed", error_code="provider_unavailable",
        error_message="模型服务不可用", worker_id="worker", lease_token=first["lease_token"],
        result_history=history,
        checkpoint=checkpoint,
    )
    continuation = core_script(output_text="继续完成。")
    resumed: list[str] = []
    original_resume = CoreHarness.resume

    async def record_resume(self, **kwargs):
        resumed.append(str(kwargs.get("turn_id") or ""))
        return await original_resume(self, **kwargs)

    monkeypatch.setattr(CoreHarness, "resume", record_resume)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: continuation,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    # Drive the explicit retry through the normal scheduler without reaching a real provider.
    async def run_retry():
        queued = await service.retry("alpha", session["id"], turn["id"])
        for _ in range(500):
            current = journal.get_turn(turn["id"])
            if current["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                return current
            await asyncio.sleep(0.01)
        raise AssertionError(f"retry did not settle: {journal.get_turn(turn['id'])}")

    retried = _run(run_retry())

    assert retried["status"] == "succeeded", retried
    assert journal.get_attempt(retried["current_attempt_id"])["trigger"] == "retry_continue"
    assert resumed == [turn["id"]], "safe retry must use AW05's journal/checkpoint assembler"
    checkpoint = journal.load_checkpoint_record(turn["id"])
    assert checkpoint is not None and checkpoint["outcome_status"] == "failed"
    assert len(story.list_entities(query="顾宁", status=None)) == 1
    provider_messages = continuation.calls[0].messages
    prompt_messages = [
        message for message in provider_messages
        if getattr(message, "role", "") == "user" and getattr(message, "content", None) == prompt
    ]
    assert len(prompt_messages) == 1, provider_messages
    assert continuation.requested_names == [], "continue from the stored tool receipt; do not resubmit the create"
