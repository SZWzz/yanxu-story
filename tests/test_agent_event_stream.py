"""Focused contracts for the Agent host's in-process event wake-up fanout."""

def test_event_fanout_is_a_standalone_host_component():
    from backend.agent_event_stream import AgentEventFanout

    fanout = AgentEventFanout()
    first = fanout.subscribe("alpha", "session-1")
    same_session = fanout.subscribe("alpha", "session-1")
    other_project = fanout.subscribe("beta", "session-1")

    event = {
        "sequence": 3,
        "type": "tool_progress",
        "status": "running",
        "turn_id": "turn-1",
        "run_id": "run-1",
        "attempt_id": "attempt-1",
        "payload": {"step": 2},
    }
    fanout.publish("alpha", "session-1", event)

    public = {key: event[key] for key in ("sequence", "type", "status", "turn_id", "payload")}
    assert first.get_nowait() == public
    assert same_session.get_nowait() == public
    assert other_project.empty()

    fanout.unsubscribe("alpha", "session-1", first)
    fanout.unsubscribe("alpha", "session-1", same_session)
    fanout.publish("alpha", "session-1", event)
    assert first.empty()
    assert same_session.empty()
    assert other_project.empty()


def test_full_event_subscriber_queue_does_not_block_the_host():
    from backend.agent_event_stream import AgentEventFanout

    fanout = AgentEventFanout(queue_maxsize=1)
    queue = fanout.subscribe("alpha", "session-1")
    queue.put_nowait({"type": "wake"})

    fanout.publish(
        "alpha",
        "session-1",
        {
            "sequence": 4,
            "type": "tool_progress",
            "status": "running",
            "turn_id": "turn-1",
            "run_id": "run-1",
            "attempt_id": "attempt-1",
            "payload": {},
        },
    )

    assert queue.qsize() == 1
    assert queue.get_nowait() == {"type": "wake"}
