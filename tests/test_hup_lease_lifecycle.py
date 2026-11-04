"""AC31 前置：lease 维护覆盖**已领取但仍在准备**的整段生命周期。

RED（修复前）：`_prepare_claimed_run` 一旦是 async（预算/上下文准备要 await），
心跳仍只在准备结束后才启动，1 秒租约在准备期就过期 → 后续 `update_turn` 被 fence。
这里用可控延迟 + 短租约做确定性复现，不依赖 1M 大用例的墙钟。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from core_script import core_script


def _service(tmp_path: Path) -> tuple[AgentService, AgentStore]:
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(store)
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: core_script(output_text="答完了。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    return service, journal


def test_a_slow_async_preparation_keeps_the_claimed_lease_alive(tmp_path, monkeypatch) -> None:
    service, journal = _service(tmp_path)
    original_claim = AgentStore.claim_attempt

    def short_lease(self, attempt_id, *, worker_id, lease_seconds=60.0):  # noqa: ANN001
        return original_claim(self, attempt_id, worker_id=worker_id, lease_seconds=1.0)

    monkeypatch.setattr(AgentStore, "claim_attempt", short_lease)

    original_prepare = AgentService._prepare_claimed_run

    async def slow_prepare(self, **kwargs):  # noqa: ANN001
        # 预算/上下文准备将来要 await（控制库是 async 端口）；这里把等待放大到租约之外。
        await asyncio.sleep(2.2)
        return original_prepare(self, **kwargs)

    monkeypatch.setattr(AgentService, "_prepare_claimed_run", slow_prepare)

    async def scenario() -> dict:
        session = service.create_session("alpha")
        preview = service.preview_context(
            "alpha", session["id"], context={"query": "写一句", "scope": "author"}
        )
        submitted = await service.submit_message(
            "alpha",
            session["id"],
            request_id="slow-prepare",
            content="写一句",
            context={
                "query": "写一句",
                "scope": "author",
                "context_preparation_id": preview["preparation_id"],
                "context_fingerprint": preview["fingerprint"],
            },
        )
        for _ in range(1500):
            turn = next(
                row for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == submitted.turn["id"]
            )
            if turn["status"] in {"succeeded", "failed", "waiting_user"}:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError(f"turn did not settle: {turn['status']}")

    done = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    assert done["status"] == "succeeded", done
    owner = journal.get_turn(done["id"]) or {}
    attempt = journal.get_attempt(str(owner.get("current_attempt_id") or ""))
    assert attempt and attempt["worker_id"] == service.worker_id, attempt
