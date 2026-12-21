"""Contracts for the in-process Agent task and cancellation-token owner."""

import asyncio


def test_task_host_deduplicates_a_live_turn_and_releases_its_state():
    from backend.agent_task_host import AgentTaskHost

    async def exercise():
        host = AgentTaskHost()
        started = asyncio.Event()
        release = asyncio.Event()
        calls = []

        async def run_turn(*args, **kwargs):
            calls.append((args, kwargs))
            started.set()
            await release.wait()

        turn = {
            "id": "turn-1",
            "current_attempt_id": "attempt-1",
            "provider": "offline",
            "model": "stub",
            "reasoning_effort": "none",
        }
        host.schedule_turn(
            "alpha", "session-1", turn, run_turn=run_turn, attempt_id="attempt-1", run_id="run-1"
        )
        first_task = host.tasks["turn-1"]
        first_token = host.tokens["turn-1"]
        host.schedule_turn(
            "alpha", "session-1", turn, run_turn=run_turn, attempt_id="attempt-1", run_id="run-1"
        )
        assert host.tasks["turn-1"] is first_task
        assert host.tokens["turn-1"] is first_token

        await asyncio.wait_for(started.wait(), timeout=0.1)
        release.set()
        await first_task
        await asyncio.sleep(0)
        assert len(calls) == 1
        assert calls[0][0] == ("alpha", "session-1", "turn-1")
        assert calls[0][1]["attempt_id"] == "attempt-1"
        assert calls[0][1]["run_id"] == "run-1"
        assert host.tasks == {}
        assert host.tokens == {}

    asyncio.run(exercise())


def test_task_host_shutdown_cancels_and_clears_owned_runs():
    from backend.agent_task_host import AgentTaskHost

    async def exercise():
        host = AgentTaskHost()
        started = asyncio.Event()

        async def run_turn(*_args, **_kwargs):
            started.set()
            await asyncio.Event().wait()

        host.schedule_turn(
            "alpha",
            "session-1",
            {"id": "turn-1", "current_attempt_id": "attempt-1"},
            run_turn=run_turn,
        )
        await asyncio.wait_for(started.wait(), timeout=0.1)
        await host.shutdown(grace_seconds=0)
        assert host.accepting is False
        assert host.tasks == {}
        assert host.tokens == {}

    asyncio.run(exercise())


def test_task_host_shutdown_cancels_awaits_and_clears_plan_tasks():
    from backend.agent_task_host import AgentTaskHost

    async def exercise():
        host = AgentTaskHost()
        started = asyncio.Event()
        cleaned_up = False

        async def run_plan(_project_id, _plan_id):
            nonlocal cleaned_up
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                cleaned_up = True

        assert host.schedule_plan("alpha", "plan-1", run_plan=run_plan) is True
        plan_task = host.plan_tasks["alpha:plan-1"]
        await asyncio.wait_for(started.wait(), timeout=0.1)

        await host.shutdown(grace_seconds=0)

        assert plan_task.done()
        assert cleaned_up is True
        assert host.plan_tasks == {}

    asyncio.run(exercise())
