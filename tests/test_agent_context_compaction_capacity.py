from __future__ import annotations

import json

import pytest

from backend.agent_store import AgentStore
from backend.execution_admission import AdmissionError
from backend.story_state import StoryStateStore


def test_one_million_token_session_can_admit_history_over_512_kib(tmp_path):
    """Large-window history must not be rejected by the legacy byte envelope cap."""

    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(title="large CJK context")
    history = [{"role": "user", "content": "界" * 180_000}]
    store.update_session_history(session["id"], history)

    serialized_history = json.dumps(history, ensure_ascii=False, separators=(",", ":"))
    assert len(serialized_history) < 480_000
    assert len(serialized_history.encode("utf-8")) > 512 * 1024

    turn = store.create_turn(
        session["id"],
        request_id="large-cjk-context",
        prompt="继续",
        provider="fixture",
        model="fixture-1m",
        config={"context_window": 1_000_000, "max_output_tokens": 16_384},
    )

    assert turn["status"] == "queued"
    assert store.find_turn_by_request(session["id"], "large-cjk-context")["id"] == turn["id"]
    attempt = store.get_attempt(turn["current_attempt_id"])
    assert attempt["base_history"] == history
