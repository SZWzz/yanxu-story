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
        first_task = host.tasks["alpha", "turn-1"]
        first_token = host.tokens["alpha", "turn-1"]
        host.schedule_turn(
            "alpha", "session-1", turn, run_turn=run_turn, attempt_id="attempt-1", run_id="run-1"
        )
        assert host.tasks["alpha", "turn-1"] is first_task
        assert host.tokens["alpha", "turn-1"] is first_token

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
        plan_task = host.plan_tasks["alpha", "plan-1"]
        await asyncio.wait_for(started.wait(), timeout=0.1)

        await host.shutdown(grace_seconds=0)

        assert plan_task.done()
        assert cleaned_up is True
        assert host.plan_tasks == {}

    asyncio.run(exercise())


def test_same_turn_in_two_projects_runs_and_cancels_independently(tmp_path, monkeypatch):
    from backend.agent_service import AgentService
    from backend.story_state import StoryStateStore

    stores = {pid: StoryStateStore(tmp_path / pid, project_id=pid) for pid in ("alpha", "beta")}
    service = AgentService(stores.__getitem__, lambda pid: tmp_path / pid)
    tokens = {}

    async def run_turn(project_id, _session_id, _turn_id, **kwargs):
        tokens[project_id] = kwargs["token"]
        await asyncio.Event().wait()

    monkeypatch.setattr(service, "_run_turn", run_turn)
    sessions = {}

    async def exercise():
        try:
            for pid in stores:
                journal = service._store(pid)
                sessions[pid] = journal.create_session()["id"]
                # Imported histories may carry identical turn and attempt IDs.
                original_id = journal._id
                with monkeypatch.context() as patch:
                    patch.setattr(journal, "_id", lambda kind: (
                        f"{kind}_shared" if kind in {"agent_turn", "agent_attempt"} else original_id(kind)
                    ))
                    journal.create_turn(sessions[pid], request_id="r", prompt="hello")
                service._schedule_queued_attempts(pid)
            await asyncio.sleep(0)
            await service.cancel("beta", sessions["beta"], "agent_turn_shared")
            assert not tokens["alpha"].cancelled
            assert tokens["beta"].cancelled
            assert service._store("alpha").get_turn("agent_turn_shared")["status"] == "queued"
        finally:
            await service.shutdown(grace_seconds=0)

    asyncio.run(exercise())


def test_forced_shutdown_signals_workers_before_cancelling_their_tasks():
    from backend.agent_task_host import AgentTaskHost

    async def exercise():
        host = AgentTaskHost()
        observed = {}

        async def worker(name, token):
            try:
                await asyncio.Event().wait()
            finally:
                observed[name] = token.cancelled

        async def run_turn(*_args, **kwargs):
            await worker("turn", kwargs["token"])

        async def run_plan(_project_id, _plan_id, token):
            await worker("plan", token)

        host.schedule_turn("alpha", "s", {"id": "t"}, run_turn=run_turn)
        host.schedule_plan("alpha", "p", run_plan=run_plan)
        await asyncio.sleep(0)
        await host.shutdown(grace_seconds=0)
        assert observed == {"plan": True, "turn": True}

    asyncio.run(exercise())


def test_rescheduled_follow_up_is_not_replayed_by_a_late_completion_callback():
    from backend.agent_task_host import AgentTaskHost

    async def exercise():
        host = AgentTaskHost()
        calls = []

        def schedule(attempt):
            host.schedule_turn("alpha", "s", {"id": "t"}, run_turn=run_turn, attempt_id=attempt)

        async def run_turn(*_args, attempt_id, **_kwargs):
            calls.append(attempt_id)
            if attempt_id == "first":
                schedule("next")
                # Another wakeup arrives after this task finishes but before its done callback.
                asyncio.get_running_loop().call_soon(schedule, "next")

        schedule("first")
        while host.tasks:
            await asyncio.sleep(0)
        assert calls == ["first", "next"]

    asyncio.run(asyncio.wait_for(exercise(), timeout=2))
