from __future__ import annotations

import asyncio

from pydantic_ai.models.function import FunctionModel

from backend.agent import AgentStore
from backend.agent_runtime import AgentRuntime
from backend.agent_runtime_store import AgentRuntimeStore
from backend.agent_runtime_worker import AgentRuntimeWorker
from backend.story_state import StoryStateStore


class _Service:
    def __init__(self, store):
        self.store = AgentStore(store)
        self.project_store = None
        self.notes_root = None

    def context_snapshot(self, *_args, **_kwargs):
        return {"project_id": "alpha", "fingerprint": "worker-test", "sources": []}


def test_worker_detaches_queued_attempt_and_can_resume_from_persistent_queue(tmp_path) -> None:
    async def stream_function(_messages, _info):
        yield "worker result"

    async def exercise():
        story_store = StoryStateStore(tmp_path, project_id="alpha")
        service = _Service(story_store)
        session = service.store.create_session("alpha")
        runtime_store = AgentRuntimeStore(story_store)
        created = runtime_store.create_logical_run(
            project_id="alpha",
            session_id=session["id"],
            prompt="运行后台任务",
            provider="fake",
            context_snapshot=service.context_snapshot(),
        )
        runtime = AgentRuntime(
            runtime_store=runtime_store,
            service=service,
            model_factory=lambda **_kwargs: FunctionModel(stream_function=stream_function),
        )
        worker = AgentRuntimeWorker(runtime=runtime, runtime_store=runtime_store, project_id="alpha")
        worker.enqueue(created["attempt"]["id"])
        result = await worker.run_once()
        return result, runtime_store.get_run(created["run"]["id"], project_id="alpha")

    result, run = asyncio.run(exercise())

    assert result["status"] == "succeeded"
    assert run["status"] == "succeeded"
