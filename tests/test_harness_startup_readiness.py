"""启动时的 Harness 发行物校验（2026-11-24 harness 连接层审计 P2）。

`verify_harness_runtime()` 只在 `CoreHarness.__init__` 里调用，而 `CoreHarness` 在
**跑回合时**才构造。后果：装错 wheel 时

- 服务正常启动；
- `/health` 返回 `{"status": "healthy"}`；
- 直到作者发第一条消息才炸。

`/health` 说 healthy 而实际不可用，是**假健康** —— 运维会以为部署成功。

判据钉三件事：
1. 启动时校验一次（不是每次请求）；
2. 校验失败时 `/health/ready` 返回 503 并说明原因；
3. **不让启动直接崩** —— 那会把「装错 wheel」变成「服务起不来」，反而更难诊断。
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent_runtime.harness_runtime import HarnessRuntimeMismatch
from backend.http.routers import system


def test_readiness_reports_a_harness_mismatch_as_503(monkeypatch):
    """发行物不一致时 `/health/ready` 必须是 503，并带诊断。"""
    monkeypatch.setattr(
        system,
        "_harness_runtime_problem",
        lambda: "装的是 0.4.0，这个构建写对的是 0.6.0a1。请重装：python scripts/build_harness_wheel.py",
    )
    app = FastAPI()
    app.include_router(system.health_router)
    app.state.runtime = _fake_runtime()
    app.state.static_root = "/nonexistent"

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["ready"] is False
    assert body["harness"]["ok"] is False
    assert "0.6.0a1" in body["harness"]["detail"]


def test_readiness_is_ok_when_the_harness_matches(monkeypatch):
    monkeypatch.setattr(system, "_harness_runtime_problem", lambda: None)
    app = FastAPI()
    app.include_router(system.health_router)
    app.state.runtime = _fake_runtime()
    app.state.static_root = "/nonexistent"

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json()["harness"]["ok"] is True


def test_the_health_summary_says_degraded_not_healthy(monkeypatch):
    """`/health` 的 `status` 也要反映这件事 —— 否则监控看的是假绿。"""
    monkeypatch.setattr(system, "_harness_runtime_problem", lambda: "装错了")
    app = FastAPI()
    app.include_router(system.health_router)
    app.state.runtime = _fake_runtime()
    app.state.static_root = "/nonexistent"

    with TestClient(app) as client:
        body = client.get("/health").json()

    assert body["status"] == "degraded"
    assert body["harness"]["ok"] is False


def test_the_problem_helper_returns_none_when_the_guard_passes(monkeypatch):
    """`_harness_runtime_problem()` 成功时返回 None，失败时返回诊断字符串。"""
    monkeypatch.setattr(system, "verify_harness_runtime", lambda: {"installed_version": "0.6.0a1"})
    assert system._harness_runtime_problem() is None

    def refuse():
        raise HarnessRuntimeMismatch("装的是 0.4.0，要求 0.6.0a1")

    monkeypatch.setattr(system, "verify_harness_runtime", refuse)
    problem = system._harness_runtime_problem()
    assert problem is not None
    assert "0.4.0" in problem


def _fake_runtime():
    class _Store:
        def list_projects(self, ensure_default=False):
            return []

    class _Context:
        story_store = _Store()

    class _Contexts:
        def get(self, notes_dir, project_id):
            return _Context()

    class _Runtime:
        config = {"app": {"name": "Yanxu Story", "version": "0.6.0a1"}, "storage": {"notes_dir": "/tmp"}}
        project_id = "default"
        project_contexts = _Contexts()

    return _Runtime()


def test_startup_verifies_the_harness_once_without_crashing(monkeypatch, tmp_path):
    """启动时校验一次；失败**不崩**，只记日志（2026-11-24 审计 P2）。

    不让启动崩的理由：那会把「装错 wheel」变成「服务起不来」，反而更难诊断 ——
    作者连 `/health` 都看不到，只能翻日志。
    """
    from backend.bootstrap import lifecycle

    calls: list[int] = []

    def refuse(_runtime):
        calls.append(1)
        raise HarnessRuntimeMismatch("装的是 0.4.0，要求 0.6.0a1")

    hooks = lifecycle.LifecycleHooks(
        prepare_directories=lambda _r: None,
        start_plugins=lambda _r, _a: None,
        stop_plugins=lambda _r: None,
        sweep_archives=lambda _r: None,
        recover_story_jobs=lambda _r: None,
        start_note_index=lambda _r: None,
        recover_story_agents=lambda _r: None,
        verify_harness=refuse,
    )
    runtime = _fake_lifecycle_runtime(tmp_path)
    app = FastAPI()

    # 不抛异常 —— 启动照常完成。
    with TestClient(app):
        import asyncio

        async def run():
            async with lifecycle.create_lifespan(runtime, hooks)(app):
                pass

        asyncio.run(run())

    assert calls == [1], "启动时应该校验一次"


def test_startup_does_not_verify_when_the_hook_is_absent(tmp_path):
    """钩子可选：没接的时候启动照常（不引入必填参数，避免打断既有调用方）。"""
    from backend.bootstrap import lifecycle

    hooks = lifecycle.LifecycleHooks(
        prepare_directories=lambda _r: None,
        start_plugins=lambda _r, _a: None,
        stop_plugins=lambda _r: None,
        sweep_archives=lambda _r: None,
        recover_story_jobs=lambda _r: None,
        start_note_index=lambda _r: None,
        recover_story_agents=lambda _r: None,
    )
    runtime = _fake_lifecycle_runtime(tmp_path)
    app = FastAPI()

    import asyncio

    async def run():
        async with lifecycle.create_lifespan(runtime, hooks)(app):
            pass

    asyncio.run(run())  # 不抛就是通过


def _fake_lifecycle_runtime(notes_dir):
    class _Runtime:
        started = False
        note_index_task = None
        local_rag_model_manager = None
        agent_service = None
        mcp_runtime = None
        config = {"storage": {"notes_dir": str(notes_dir)}, "app": {"name": "Yanxu Story", "version": "0.6.0a1"}}
        project_id = "default"

    return _Runtime()
