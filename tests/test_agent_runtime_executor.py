from __future__ import annotations

import asyncio

from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from backend.agent import AgentStore
from backend.agent_runtime import AgentRuntime
from backend.agent_runtime_store import AgentRuntimeStore
from backend.story_state import StoryStateStore


class _Service:
    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        self.store = None
        self.project_store = None
        self.notes_root = None
        self.tool_calls: list[tuple[str, dict]] = []

    def context_snapshot(self, payload=None, *, content: str = ""):
        return {
            "project_id": self.project_id,
            "page": "workspace",
            "scope": "project",
            "fingerprint": "context-test",
            "sources": [],
        }

    def run_tool(self, tool_name, arguments, context):
        self.tool_calls.append((tool_name, dict(arguments)))
        return {"project_id": self.project_id, "value": "灯塔规则"}


def _runtime(tmp_path, *, model_factory, tool_registrar=None):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = _Service("alpha")
    service.store = AgentStore(story_store)
    session = service.store.create_session("alpha")
    runtime_store = AgentRuntimeStore(story_store)
    created = runtime_store.create_logical_run(
        project_id="alpha",
        session_id=session["id"],
        prompt="读取故事上下文",
        provider="fake",
        model="fake-local",
        context_snapshot=service.context_snapshot(),
    )
    runtime = AgentRuntime(
        runtime_store=runtime_store,
        service=service,
        model_factory=model_factory,
        tool_registrar=tool_registrar,
    )
    return runtime, runtime_store, created, service


def test_runtime_persists_pydantic_events_and_product_assistant_message(tmp_path) -> None:
    async def stream_function(messages, _info):
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            yield "上下文已读取"
        else:
            yield {0: DeltaToolCall(name="read_context", json_args='{"topic":"story"}', tool_call_id="read-1")}

    def register(agent):
        @agent.tool_plain
        def read_context(topic: str) -> str:
            return f"{topic}: 灯塔规则"

    model = FunctionModel(stream_function=stream_function)
    runtime, runtime_store, created, service = _runtime(
        tmp_path,
        model_factory=lambda **_kwargs: model,
        tool_registrar=register,
    )

    result = asyncio.run(runtime.run_attempt(project_id="alpha", attempt_id=created["attempt"]["id"]))

    assert result["status"] == "succeeded"
    run = runtime_store.get_run(created["run"]["id"], project_id="alpha")
    assert run["status"] == "succeeded"
    assert run["attempts"][0]["status"] == "succeeded"
    assert [event["type"] for event in runtime_store.events(project_id="alpha", run_id=created["run"]["id"])] == [
        "run_queued",
        "run_started",
        "context_ready",
        "model_started",
        "model_progress",
        "tool_requested",
        "tool_started",
        "tool_finished",
        "reasoning_summary",
        "final_message",
    ]
    assert service.store.get_session(created["run"]["session_id"], "alpha")["messages"][-1]["content"]["text"] == "上下文已读取"


def test_runtime_stages_deferred_approval_without_executing_the_tool(tmp_path) -> None:
    executions: list[str] = []

    async def stream_function(messages, _info):
        yield {0: DeltaToolCall(name="write_story", json_args='{"title":"灯塔"}', tool_call_id="write-1")}

    def register(agent):
        @agent.tool_plain(requires_approval=True)
        def write_story(title: str) -> str:
            executions.append(title)
            return "saved"

    runtime, runtime_store, created, _service = _runtime(
        tmp_path,
        model_factory=lambda **_kwargs: FunctionModel(stream_function=stream_function),
        tool_registrar=register,
    )

    result = asyncio.run(runtime.run_attempt(project_id="alpha", attempt_id=created["attempt"]["id"]))

    assert result["status"] == "waiting_approval"
    assert executions == []
    run = runtime_store.get_run(created["run"]["id"], project_id="alpha")
    assert run["status"] == "waiting_approval"
    approvals = runtime_store.list_approvals(project_id="alpha", run_id=created["run"]["id"])
    assert len(approvals) == 1
    assert approvals[0]["status"] == "pending"
    event_types = [
        event["type"]
        for event in runtime_store.events(project_id="alpha", run_id=created["run"]["id"])
    ]
    assert "tool_started" not in event_types
    assert "tool_finished" not in event_types


def test_runtime_provider_failure_is_explicit_and_never_success(tmp_path) -> None:
    runtime, runtime_store, created, _service = _runtime(
        tmp_path,
        model_factory=lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("provider unavailable")),
    )

    result = asyncio.run(runtime.run_attempt(project_id="alpha", attempt_id=created["attempt"]["id"]))

    assert result["status"] == "failed"
    run = runtime_store.get_run(created["run"]["id"], project_id="alpha")
    assert run["status"] == "failed"
    assert run["error"]["code"] == "provider_failed"


def test_runtime_approval_resume_uses_new_attempt_and_executes_only_after_approval(tmp_path) -> None:
    executions: list[str] = []

    async def stream_function(messages, _info):
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            yield "已按作者批准写入"
        else:
            yield {0: DeltaToolCall(name="write_story", json_args='{"title":"灯塔"}', tool_call_id="write-1")}

    def register(agent):
        @agent.tool_plain(requires_approval=True)
        def write_story(title: str) -> str:
            executions.append(title)
            return "saved"

    runtime, runtime_store, created, _service = _runtime(
        tmp_path,
        model_factory=lambda **_kwargs: FunctionModel(stream_function=stream_function),
        tool_registrar=register,
    )
    first = asyncio.run(runtime.run_attempt(project_id="alpha", attempt_id=created["attempt"]["id"]))
    approval = runtime_store.list_approvals(project_id="alpha", run_id=created["run"]["id"])[0]
    runtime_store.resolve_approval(
        project_id="alpha",
        run_id=created["run"]["id"],
        approval_id=approval["id"],
        decision="approved",
        decision_version=approval["version"],
        decided_by="author",
    )
    resumed = runtime_store.create_approval_resume_attempt(
        project_id="alpha", run_id=created["run"]["id"], batch_id=approval["batch_id"]
    )
    second = asyncio.run(runtime.run_attempt(project_id="alpha", attempt_id=resumed["id"]))

    assert first["status"] == "waiting_approval"
    assert second["status"] == "succeeded"
    assert executions == ["灯塔"]
    run = runtime_store.get_run(created["run"]["id"], project_id="alpha")
    assert run["status"] == "succeeded"
    assert run["attempts"][1]["pydantic_run_id"] != run["attempts"][0]["pydantic_run_id"]


def test_runtime_limits_are_cumulative_across_attempts(tmp_path) -> None:
    async def stream_function(_messages, _info):
        yield "仍允许最后一次模型请求"

    runtime, runtime_store, created, _service = _runtime(
        tmp_path,
        model_factory=lambda **_kwargs: FunctionModel(stream_function=stream_function),
    )
    runtime_store.set_run_status(
        project_id="alpha",
        run_id=created["run"]["id"],
        status="queued",
        model_request_count=7,
    )

    result = asyncio.run(runtime.run_attempt(project_id="alpha", attempt_id=created["attempt"]["id"]))

    assert result["status"] == "succeeded"
    run = runtime_store.get_run(created["run"]["id"], project_id="alpha")
    assert run["model_request_count"] == 8


def test_late_worker_failure_cannot_overwrite_recovered_outcome_unknown(tmp_path) -> None:
    async def exercise():
        story_store = StoryStateStore(tmp_path, project_id="alpha")
        service = _Service("alpha")
        service.store = AgentStore(story_store)
        session = service.store.create_session("alpha")
        runtime_store = AgentRuntimeStore(story_store)
        created = runtime_store.create_logical_run(
            project_id="alpha",
            session_id=session["id"],
            prompt="可能已经落盘的写入",
            provider="fake",
            context_snapshot=service.context_snapshot(),
        )
        runtime = AgentRuntime(runtime_store=runtime_store, service=service)
        claimed = runtime_store.claim_attempt(
            project_id="alpha", attempt_id=created["attempt"]["id"], worker_id="late-worker"
        )
        assert claimed is not None
        with story_store._connect() as connection:
            connection.execute(
                "UPDATE agent_run_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
                (created["attempt"]["id"],),
            )
        runtime_store.recover_expired_attempts(project_id="alpha")
        result = await runtime._finish_error(
            project_id="alpha",
            run_id=created["run"]["id"],
            attempt_id=created["attempt"]["id"],
            error={"status": "failed", "code": "provider_failed", "message": "late result"},
            active_elapsed_ms=20,
        )
        return result, runtime_store.get_run(created["run"]["id"], project_id="alpha"), runtime_store

    result, run, runtime_store = asyncio.run(exercise())

    assert result["status"] == "outcome_unknown"
    assert run["status"] == "outcome_unknown"
    assert run["attempts"][0]["status"] == "outcome_unknown"
    assert all(event["type"] != "run_failed" for event in runtime_store.events(project_id="alpha", run_id=run["id"]))


def test_runtime_passes_effective_reasoning_to_pydantic_model_settings(tmp_path) -> None:
    seen_settings: list[dict] = []

    async def stream_function(_messages, info):
        seen_settings.append(dict(info.model_settings or {}))
        yield "reasoned result"

    async def exercise():
        story_store = StoryStateStore(tmp_path, project_id="alpha")
        service = _Service("alpha")
        service.store = AgentStore(story_store)
        session = service.store.create_session("alpha")
        runtime_store = AgentRuntimeStore(story_store)
        created = runtime_store.create_logical_run(
            project_id="alpha",
            session_id=session["id"],
            prompt="读取上下文",
            provider="fake",
            model="fake-local",
            effective_reasoning_effort="high",
            context_snapshot=service.context_snapshot(),
        )
        runtime = AgentRuntime(
            runtime_store=runtime_store,
            service=service,
            model_factory=lambda **_kwargs: FunctionModel(stream_function=stream_function),
        )
        return await runtime.run_attempt(project_id="alpha", attempt_id=created["attempt"]["id"])

    result = asyncio.run(exercise())

    assert result["status"] == "succeeded"
    assert seen_settings
    assert seen_settings[0]["openai_reasoning_effort"] == "high"
