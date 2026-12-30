"""P1 tests: safe, idempotent agent.sqlite3 compaction and invariants."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from backend.agent_store import AgentStore
from backend.agent_store_compaction import compact_agent_database
from backend.story_state import StoryStateStore


def _agent_store(tmp_path: Path, project_id: str = "alpha") -> AgentStore:
    story = StoryStateStore(tmp_path, project_id=project_id)
    story.get_project()
    return AgentStore(story)


def _run_terminal_turn(
    store: AgentStore,
    session_id: str,
    *,
    request_id: str,
    prompt: str,
    answer: str,
    history: list[dict],
    delta_count: int = 20,
    with_superseded_retry: bool = False,
    with_checkpoint: bool = False,
) -> dict:
    turn = store.create_turn(session_id, request_id=request_id, prompt=prompt)
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="w1")
    assert attempt is not None
    if with_superseded_retry:
        store.finalize_terminal(
            attempt_id=attempt["id"],
            status="failed",
            error_code="transient",
            error_message="重试前失败",
            worker_id="w1",
            lease_token=attempt["lease_token"],
            result_history=history,
        )
        retry = store.create_retry_attempt(turn["id"], trigger="retry")
        attempt = store.claim_attempt(retry["id"], worker_id="w1")
        assert attempt is not None

    for idx in range(delta_count):
        store.append_event(
            session_id,
            turn_id=turn["id"],
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            event_type="assistant_message_delta",
            status="running",
            payload={"text_delta": f"段{idx}"},
            worker_id="w1",
            lease_token=attempt["lease_token"],
        )

    finalized = store.finalize_success(
        attempt_id=attempt["id"],
        assistant_text=answer,
        result_history=history,
        worker_id="w1",
        lease_token=attempt["lease_token"],
        run_id=attempt["run_id"],
        assistant_event_payload={"text": answer},
    )
    if with_checkpoint:
        with store._connect() as connection:
            connection.execute(
                """INSERT OR REPLACE INTO agent_v2_checkpoints
                (id, project_id, session_id, turn_id, attempt_id, run_id,
                 schema_version, engine_id, outcome_status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, 'storyide-agent-core', 'completed', ?, '2026-01-01T00:00:00+00:00')""",
                (
                    f"ckpt_{turn['id']}",
                    store.project_id,
                    session_id,
                    turn["id"],
                    attempt["id"],
                    attempt["run_id"],
                    json.dumps({"big": "断" * 4000}, ensure_ascii=False),
                ),
            )
    return {"turn": finalized["turn"], "attempt": attempt}


def test_compaction_prunes_old_noise_while_preserving_invariants_and_shrinking_db(tmp_path: Path) -> None:
    store = _agent_store(tmp_path, "alpha")
    session = store.create_session(title="长对话")

    large_blob = "历史设定正文" * 2000
    turns_meta = []
    history: list[dict] = []
    for i in range(6):
        history = [
            *history,
            {"role": "user", "content": f"问题{i}: " + large_blob},
            {"role": "assistant", "content": f"回答{i}: " + large_blob},
        ]
        turns_meta.append(
            _run_terminal_turn(
                store,
                session["id"],
                request_id=f"req-{i}",
                prompt=f"问题{i}",
                answer=f"回答{i}",
                history=history,
                delta_count=25,
                with_superseded_retry=(i in {0, 5}),
                with_checkpoint=True,
            )
        )

    # Record a trailing delta event that happens to be the session MAX(sequence)
    active_turn = store.create_turn(session["id"], request_id="req-active", prompt="进行中")
    active_attempt = store.claim_attempt(active_turn["current_attempt_id"], worker_id="w1")
    assert active_attempt is not None
    trailing_active_delta = store.append_event(
        session["id"],
        turn_id=active_turn["id"],
        run_id=active_attempt["run_id"],
        attempt_id=active_attempt["id"],
        event_type="assistant_message_delta",
        status="running",
        payload={"text_delta": "流式输出中"},
        worker_id="w1",
        lease_token=active_attempt["lease_token"],
    )
    max_seq_before = store.event_head(session["id"])
    assert max_seq_before == trailing_active_delta["sequence"]

    # Also add an inline transcript entry > 1 KB to test lossless compression
    large_tool_msg = {"role": "tool", "content": "工具返回内容重复文本" * 300, "tool_call_id": "tc-1"}
    expected_sha = hashlib.sha256(
        json.dumps(large_tool_msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    store.append_transcript_entries(
        session["id"],
        [{"entry_id": "inline-big", "message": large_tool_msg}],
    )

    size_before = store.story_store.agent_db_path.stat().st_size

    dry = compact_agent_database(store, keep_recent_turns_per_session=3, vacuum=False, dry_run=True)
    assert dry["dry_run"] is True
    # Incremental hook on finalize_success already stripped deltas on turns 0..2;
    # explicit compaction strips the remaining 3 recent terminal turns' deltas too.
    assert dry["deleted_delta_events"] == 3 * 25
    assert dry["pruned_attempts"] >= 3
    assert dry["pruned_turns"] == 3
    assert dry["deleted_checkpoints"] == 3

    report = compact_agent_database(store, keep_recent_turns_per_session=3, vacuum=True, dry_run=False)
    size_after = store.story_store.agent_db_path.stat().st_size

    assert report["deleted_delta_events"] == 3 * 25
    assert report["pruned_turns"] == 3
    assert report["deleted_checkpoints"] == 3
    assert report["compressed_transcript_entries"] >= 1
    assert size_after < size_before

    # Watermark / MAX(sequence) NEVER regresses; active turn delta is untouched
    assert store.event_head(session["id"]) == max_seq_before
    events = store.list_events(session["id"], limit=500)
    assert max(e["sequence"] for e in events) == max_seq_before
    active_deltas = [
        e for e in events if e["turn_id"] == active_turn["id"] and e["type"] == "assistant_message_delta"
    ]
    assert len(active_deltas) == 1
    # All non-delta events preserved for every turn
    for meta in turns_meta:
        t_events = [e for e in events if e["turn_id"] == meta["turn"]["id"]]
        assert any(e["type"] == "assistant_message_completed" for e in t_events)
        assert any(e["type"] == "run_finished" for e in t_events)
        assert not any(e["type"] == "assistant_message_delta" for e in t_events)

    # Session history, prompts, and assistant_text are 100% intact
    reloaded_session = store.get_session(session["id"])
    assert reloaded_session["message_history"] == history
    for i, meta in enumerate(turns_meta):
        reloaded_turn = store.get_turn(meta["turn"]["id"])
        assert reloaded_turn["prompt"] == f"问题{i}"
        assert reloaded_turn["assistant_text"] == f"回答{i}"
        if i < 3:
            assert reloaded_turn["message_history"] == []
        else:
            # Latest K=3 terminal turns retain full history for retry/regenerate
            assert len(reloaded_turn["message_history"]) > 0

    # Superseded retry attempt on latest turn was pruned while latest attempt stayed full
    latest_attempts = store.list_attempts(turns_meta[5]["turn"]["id"])
    assert len(latest_attempts) == 2
    assert latest_attempts[0]["result_history"] == []
    assert len(latest_attempts[1]["result_history"]) > 0

    # Transcript entry decompresses transparently with exact payload_sha256
    transcript = store.list_transcript_entries(session["id"], limit=500)
    big_entry = next(e for e in transcript["entries"] if e["entry_id"] == "inline-big")
    assert big_entry["message"] == large_tool_msg
    assert big_entry["payload_sha256"] == expected_sha

    # Timeline projection still succeeds
    timeline = store.get_timeline(session["id"])
    assert len(timeline["turns"]) == 7

    # Second run is idempotent
    second = compact_agent_database(store, keep_recent_turns_per_session=3, vacuum=False, dry_run=False)
    assert second["deleted_delta_events"] == 0
    assert second["pruned_turns"] == 0
    assert second["deleted_checkpoints"] == 0
    assert second["compressed_transcript_entries"] == 0


def test_compaction_preserves_session_max_sequence_even_when_it_is_a_terminal_delta(tmp_path: Path) -> None:
    store = _agent_store(tmp_path, "alpha")
    session = store.create_session(title="尾部 delta")
    meta = _run_terminal_turn(
        store,
        session["id"],
        request_id="req-tail",
        prompt="hi",
        answer="ok",
        history=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}],
        delta_count=3,
    )
    # Manually append a synthetic terminal-turn delta as the absolute MAX(sequence)
    with store._connect() as connection:
        head = int(connection.execute("SELECT MAX(sequence) FROM agent_v2_events").fetchone()[0])
        connection.execute(
            """INSERT INTO agent_v2_events
            (session_id, project_id, turn_id, run_id, attempt_id, sequence,
             type, status, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'assistant_message_delta', 'running', '{"text_delta":"last"}', '2026-01-01T00:00:00+00:00')""",
            (session["id"], "alpha", meta["turn"]["id"], meta["attempt"]["run_id"], meta["attempt"]["id"], head + 1),
        )
        connection.execute(
            "UPDATE agent_v2_event_state SET last_sequence = ? WHERE project_id = 'alpha' AND session_id = ?",
            (head + 1, session["id"]),
        )

    compact_agent_database(store, keep_recent_turns_per_session=0, vacuum=False)
    assert store.event_head(session["id"]) == head + 1
    deltas_left = [
        e for e in store.list_events(session["id"], limit=200) if e["type"] == "assistant_message_delta"
    ]
    assert len(deltas_left) == 1
    assert deltas_left[0]["sequence"] == head + 1


def test_compaction_skips_active_waiting_and_child_run_turns_and_isolates_projects(tmp_path: Path) -> None:
    alpha = _agent_store(tmp_path, "alpha")
    beta = _agent_store(tmp_path, "beta")
    s_alpha = alpha.create_session(title="A")
    s_beta = beta.create_session(title="B")

    # Alpha: 4 terminal turns + 1 waiting_user turn + 1 terminal turn with active child run
    for i in range(4):
        _run_terminal_turn(
            alpha, s_alpha["id"], request_id=f"a-{i}", prompt=f"p{i}", answer=f"a{i}",
            history=[{"role": "user", "content": f"p{i}"}, {"role": "assistant", "content": f"a{i}"}],
            delta_count=4, with_checkpoint=True,
        )
    # Waiting user turn
    w_turn = alpha.create_turn(s_alpha["id"], request_id="a-wait", prompt="待审批")
    w_attempt = alpha.claim_attempt(w_turn["current_attempt_id"], worker_id="w1")
    assert w_attempt is not None
    alpha.persist_deferred_interaction(
        turn_id=w_turn["id"],
        attempt_id=w_attempt["id"],
        pending={
            "kind": "approval",
            "items": [{"interaction_id": "int-1", "tool_call_id": "tc-w", "tool_name": "edit", "args": {}}],
        },
        result_history=[{"role": "user", "content": "待审批"}],
        worker_id="w1",
        lease_token=w_attempt["lease_token"],
    )
    # Terminal turn with active child run in its own session (since s_alpha has a waiting turn)
    s_alpha_child = alpha.create_session(title="A-child")
    c_meta = _run_terminal_turn(
        alpha, s_alpha_child["id"], request_id="a-child", prompt="有子任务", answer="主答",
        history=[{"role": "user", "content": "有子任务"}, {"role": "assistant", "content": "主答"}],
        delta_count=3, with_checkpoint=True,
    )
    with alpha._connect() as connection:
        connection.execute(
            """INSERT INTO agent_v2_child_runs
            (child_run_id, project_id, parent_turn_id, parent_attempt_id, parent_run_id,
             parent_task_id, spawn_identity, call_id, profile, status, instruction, created_at, updated_at)
            VALUES ('cr-1', 'alpha', ?, ?, ?, 'pt-1', 'sp-1', 'call-1', 'readonly-analysis', 'running', 'check', '2026-01-01', '2026-01-01')""",
            (c_meta["turn"]["id"], c_meta["attempt"]["id"], c_meta["attempt"]["run_id"]),
        )

    # Beta: 1 terminal turn with deltas
    b_meta = _run_terminal_turn(
        beta, s_beta["id"], request_id="b-0", prompt="bp", answer="ba",
        history=[{"role": "user", "content": "bp"}, {"role": "assistant", "content": "ba"}],
        delta_count=5, with_checkpoint=True,
    )

    compact_agent_database(alpha, keep_recent_turns_per_session=1, vacuum=False)

    # Waiting turn untouched
    assert alpha.get_turn(w_turn["id"])["status"] == "waiting_user"
    assert alpha.get_interaction("int-1")["status"] == "pending"

    # Turn with active child run untouched (its 3 deltas & checkpoint stay)
    alpha_child_events = alpha.list_events(s_alpha_child["id"], limit=200)
    assert len([e for e in alpha_child_events if e["turn_id"] == c_meta["turn"]["id"] and e["type"] == "assistant_message_delta"]) == 3
    with alpha._connect() as connection:
        ckpt = connection.execute(
            "SELECT 1 FROM agent_v2_checkpoints WHERE turn_id = ?", (c_meta["turn"]["id"],)
        ).fetchone()
    assert ckpt is not None

    # Beta completely untouched!
    beta_events = beta.list_events(s_beta["id"], limit=200)
    assert len([e for e in beta_events if e["turn_id"] == b_meta["turn"]["id"] and e["type"] == "assistant_message_delta"]) == 5
