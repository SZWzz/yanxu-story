"""Contracts for the per-session host gate that serializes Agent turns."""

import asyncio


def test_turn_gate_waits_for_prior_active_turn_then_releases():
    from backend.agent_turn_order import AgentTurnOrder

    class Token:
        cancelled = False

    async def exercise():
        turns = [
            {"id": "turn-1", "status": "running"},
            {"id": "turn-2", "status": "queued"},
        ]
        gate = AgentTurnOrder()
        waiting = asyncio.create_task(
            gate.wait_for_turn_order(
                "alpha", "session-1", "turn-2", Token(), load_turns=lambda: turns
            )
        )
        await asyncio.sleep(0)
        turns[0]["status"] = "succeeded"
        await gate.notify_session("alpha", "session-1")
        return await asyncio.wait_for(waiting, timeout=0.1)

    assert asyncio.run(exercise()) is True


def test_turn_gate_observes_cancellation_while_waiting():
    from backend.agent_turn_order import AgentTurnOrder

    class Token:
        cancelled = False

    async def exercise():
        token = Token()
        gate = AgentTurnOrder()
        waiting = asyncio.create_task(
            gate.wait_for_turn_order(
                "alpha",
                "session-1",
                "turn-2",
                token,
                load_turns=lambda: [
                    {"id": "turn-1", "status": "running"},
                    {"id": "turn-2", "status": "queued"},
                ],
            )
        )
        await asyncio.sleep(0)
        token.cancelled = True
        await gate.notify_session("alpha", "session-1")
        return await asyncio.wait_for(waiting, timeout=0.1)

    assert asyncio.run(exercise()) is False
