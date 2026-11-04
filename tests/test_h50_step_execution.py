"""H50-11（真实执行第一片）：manifest → 核心引擎 → run 快照 → 验收。

模型是**注入的脚本化流**（测试替身），不是真实 provider；断言只覆盖"确实发生过的事实"：
停止原因、消息数、最终文本摘要、run 版本，以及后续验收能否前进到下一步。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_core.types import (
    AgentContext,
    AssistantMessage,
    StopReason,
    TextContent,
    UserMessage,
)
from backend.agent_runtime.step_execution import prompt_from_manifest, run_step_with_manifest
from backend.agent_runtime.step_run import complete_task
from yanxu_harness.context.step_assembler import StepMaterialResolutionRequest
from yanxu_harness.context.step_context import StepMaterialKind, StepMaterialSource
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)
from test_h50_step_context_manifest import _Chapters, _request, _serve


class _Stream:
    """最小流：第二次以后的请求返回不带工具的收尾消息（避免无限续轮）。"""

    def __init__(self, text: str, on_call=None) -> None:  # noqa: ANN001
        self._text = text
        self.calls: list[list] = []
        self._on_call = on_call

    async def __call__(self, model, context, options=None):  # noqa: ANN001
        await asyncio.sleep(0)
        if self._on_call is not None and not self.calls:
            self._on_call()
        self.calls.append(list(context.messages))
        return self

    def __aiter__(self):
        self._done = False
        return self

    async def __anext__(self):
        if self._done:
            raise StopAsyncIteration
        self._done = True
        return {"type": "text_delta", "text": self._text}

    async def result(self):
        return AssistantMessage(content=[TextContent(text=self._text)], stop_reason=StopReason.STOP)


def test_a_step_runs_through_the_core_engine_and_records_the_run(tmp_path: Path) -> None:
    chapters = _Chapters(
        {"ch-1": {"chapter_id": "ch-1", "title": "第一章", "content": "雨落在旧站台。", "version": 3}}
    )
    observed: dict = {}

    async def body(store, assembler, plan_id, binding_id) -> None:  # noqa: ANN001
        request = StepMaterialResolutionRequest(
            namespace="alpha",
            scope="alpha",
            source=StepMaterialSource.HOST,
            kind=StepMaterialKind.HOST_FACT,
            source_id="chapter:ch-1",
            source_version="3",
            required=True,
        )
        assemble_kwargs = dict(
            namespace="alpha",
            plan_id=plan_id,
            step_id="gather",
            binding_id=binding_id,
            scope="alpha",
            additional_sources=[request],
        )
        manifest = await assembler.assemble(**assemble_kwargs)
        # 先看提示词确实来自 manifest（含被组装的正文）。
        assert "雨落在旧站台。" in prompt_from_manifest(manifest)

        # manifest 在**第一次模型请求之前**已经落库（"请求前提交"）。
        from backend.agent_runtime.step_manifest_log import StepManifestLog

        log = StepManifestLog(store.path)
        log.publish(manifest)
        published_at_call: dict[str, bool] = {}

        def probe() -> None:
            published_at_call["value"] = len(log.read(binding_id)) > 0

        bindings = await store.read_plan_bindings("alpha", plan_id)
        binding = tuple(bindings)[0]
        task = await store.read_task(binding.task_id)
        stream = _Stream("读到第一章：雨落在旧站台。", on_call=probe)
        manifest, state = await run_step_with_manifest(
            store,
            assembler=assembler,
            manifest_log=log,
            binding=binding,
            session_id=task.session_id,
            stream_fn=stream,
            tools=[],
            assemble_kwargs=assemble_kwargs,
        )
        observed["state"] = state

        assert state["status"] == "completed"
        assert published_at_call.get("value") is True, "manifest 必须在 Provider 请求前已落库"
        # "manifest 即实送"：模型收到的第一问与 manifest 拼出的提示词**逐字节相同**。
        assert getattr(stream.calls[0][0], "content", "") == prompt_from_manifest(manifest)
        assert state["message_count"] >= 2  # user 提示 + assistant 收尾
        assert "雨落在旧站台。" in getattr(stream.calls[0][0], "content", "")
        # AC37：材料只能以 user 身份进入，且本次 Step 不夹带历史 transcript（不拆 tool pair）。
        assert isinstance(stream.calls[0][0], UserMessage)
        assert len(stream.calls[0]) == 1, "本次 Step 的上下文里不应混入既有 transcript"
        assert state["final_text_chars"] == len("读到第一章：雨落在旧站台。")
        assert state["run_version"] == 1

        await complete_task(store, binding.task_id, reason="work_completed")

        verifiers = VerifierRegistry()

        async def verifier(criterion, evidence) -> VerificationDecision:  # noqa: ANN001
            return VerificationDecision(AcceptanceResult.ACCEPTED, "candidate_present")

        verifiers.register("plan.candidate_present", "1", verifier)

        async def reader(inner_binding, task, run) -> EvidenceSnapshot:  # noqa: ANN001
            return EvidenceSnapshot(
                namespace=inner_binding.namespace,
                plan_id=inner_binding.plan_id,
                revision=inner_binding.revision,
                step_id=inner_binding.step_id,
                binding_id=inner_binding.binding_id,
                task_id=task.task_id,
                run_id=run.run_id,
                run_version=run.version,
                evidence_refs=("artifact:gathered",),
                payload={"candidate": "gathered-notes"},
            )

        coordinator = AcceptanceCoordinator(store, reader, verifiers)
        records = await coordinator.accept_step(
            "alpha", plan_id, "gather", request_id="req-accept", principal="author:alpha"
        )
        assert records
        page = await store.read_ready_steps("alpha")
        assert any(item.step_id == "outline" for item in page.candidates)

    _serve(tmp_path, body, chapters=chapters)
    assert observed["state"]["run_id"].startswith("plan-run-")


def test_a_manifest_that_cannot_be_published_never_reaches_the_model(tmp_path: Path) -> None:
    """MANIFEST 提交失败 → 零 Provider 调用（AC35 的一半）。"""

    import sqlite3
    from types import SimpleNamespace

    from backend.agent_runtime.step_manifest_log import StepManifestLog

    database = tmp_path / "agent.sqlite3"
    log = StepManifestLog(database)
    calls: list[list] = []

    class _Assembler:
        async def assemble(self, **kwargs):  # noqa: ANN003
            return SimpleNamespace(
                digest="",  # 非法摘要：publish 必须拒绝
                binding_id="b1",
                plan_id="plan-h50",
                step_id="gather",
                namespace="alpha",
                created_at=1.0,
                materials=(),
            )

    async def _stream(model, context, options=None):  # noqa: ANN001
        calls.append(list(context.messages))
        raise AssertionError("发布失败时不应调用模型")

    binding = SimpleNamespace(
        namespace="alpha", plan_id="plan-h50", binding_id="b1", run_id="run-1", revision=1, step_id="gather"
    )

    with pytest.raises(ValueError):
        asyncio.run(
            asyncio.wait_for(
                run_step_with_manifest(
                    SimpleNamespace(save_run=None),
                    assembler=_Assembler(),
                    manifest_log=log,
                    binding=binding,
                    session_id="session-1",
                    stream_fn=_stream,
                    tools=[],
                ),
                timeout=10,
            )
        )
    assert calls == []
    assert sqlite3.connect(database).execute("SELECT COUNT(*) FROM step_context_manifests").fetchone()[0] == 0
