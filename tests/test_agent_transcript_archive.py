from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from backend.agent_store import AGENT_SCHEMA_VERSION, AgentConflict, AgentStore

from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    message_to_json,
)
from backend.agent_runtime.checkpoint import from_record
from backend.story_state import StoryStateStore


def _store(path, project_id: str = "alpha") -> AgentStore:
    return AgentStore(StoryStateStore(path, project_id=project_id))


def test_session_history_over_legacy_character_limit_survives_reopen(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="long transcript")
    history = [{"role": "user", "content": "界" * 500_100}]

    store.update_session_history(session["id"], history)
    reopened = _store(tmp_path)
    migration = reopened.migrate_legacy_transcript(session["id"])
    migrated_again = reopened.migrate_legacy_transcript(session["id"])

    assert reopened.get_session(session["id"])["message_history"] == history
    assert migration["migrated_count"] == 1
    assert migration["legacy_history_incomplete"] is True
    assert migrated_again["migrated_count"] == 0
    archived = reopened.list_transcript_entries(session["id"], limit=1)
    assert archived["legacy_history_incomplete"] is True
    assert archived["entries"][0]["message"] == history[0]
    assert archived["entries"][0]["source_locator"] == "agent_v2_sessions.message_history_json[0]"


def test_transcript_archive_chunks_and_pages_immutable_history(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="archived transcript")
    large_message = {"role": "tool", "content": "界" * 480_001, "tool_call_id": "call-long"}
    messages = [
        {"role": "user", "content": f"第 {index} 条"}
        for index in range(1_001)
    ]
    messages.insert(501, large_message)
    entries = [
        {
            "entry_id": f"entry-{index:04d}",
            "turn_id": "turn-long",
            "attempt_id": "attempt-long",
            "message": message,
            "visibility": "model_history",
            "operation_id": "operation-long" if message is large_message else None,
        }
        for index, message in enumerate(messages)
    ]

    appended = store.append_transcript_entries(
        session["id"], entries, expected_head_revision=0
    )
    snapshot = store.create_transcript_snapshot(
        session["id"], expected_head_revision=appended["head_revision"]
    )
    later = store.append_transcript_entries(
        session["id"],
        [{"entry_id": "entry-after-snapshot", "message": {"role": "user", "content": "后续"}}],
        expected_head_revision=appended["head_revision"],
    )

    assert appended["appended_count"] == 1_002
    assert appended["committed_sequence"] == 1_002
    assert appended["head_revision"] == 1
    assert appended["chunked_entry_count"] == 1
    assert later["committed_sequence"] == 1_003

    pages = []
    after = 0
    while True:
        page = store.list_transcript_entries(
            session["id"], after_sequence=after, limit=173, snapshot_id=snapshot["snapshot_id"]
        )
        pages.extend(page["entries"])
        if page["next_after_sequence"] is None:
            break
        after = page["next_after_sequence"]

    assert len(pages) == 1_002
    restored_large = next(item for item in pages if item["entry_id"] == "entry-0501")
    assert restored_large["message"] == large_message
    assert restored_large["tool_call_id"] == "call-long"
    assert restored_large["operation_id"] == "operation-long"
    expected_hash = hashlib.sha256(
        json.dumps(large_message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert restored_large["payload_sha256"] == expected_hash

    reopened = _store(tmp_path)
    reopened_snapshot = reopened.get_transcript_snapshot(
        session["id"], snapshot["snapshot_id"]
    )
    assert reopened_snapshot == snapshot
    restored_after_restart = reopened.list_transcript_entries(
        session["id"], after_sequence=501, limit=1, snapshot_id=snapshot["snapshot_id"]
    )["entries"][0]
    assert restored_after_restart["message"] == large_message
    assert reopened.list_transcript_entries(session["id"], limit=10)["committed_sequence"] == 1_003


def test_legacy_migration_and_its_marker_commit_together(tmp_path):
    store = _store(tmp_path)
    session_id = store.create_session()["id"]
    original = [{"role": "user", "content": "历史" * 20_000}]
    store.update_session_history(session_id, original)
    with store._connect() as connection:
        connection.execute(
            """CREATE TRIGGER fail_migration_marker
            BEFORE UPDATE OF transcript_legacy_migrated ON agent_v2_sessions
            BEGIN SELECT RAISE(ABORT, 'marker failure'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="marker failure"):
        store.migrate_legacy_transcript(session_id)
    with store._connect() as connection:
        connection.execute("DROP TRIGGER fail_migration_marker")
        assert connection.execute("SELECT COUNT(*) FROM agent_v2_transcript_entries").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM agent_v2_transcript_chunks").fetchone()[0] == 0
    assert store.get_session(session_id)["transcript_head_revision"] == 0
    assert store.migrate_legacy_transcript(session_id)["migrated_count"] == 1
    assert store.migrate_legacy_transcript(session_id)["migrated_count"] == 0
    assert store.list_transcript_entries(session_id)["entries"][0]["message"] == original[0]


def test_transcript_append_is_idempotent_and_cas_conflict_is_atomic(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="CAS transcript")
    first = [{"entry_id": "entry-a", "message": {"role": "user", "content": "原文"}}]
    appended = store.append_transcript_entries(
        session["id"], first, expected_head_revision=0
    )
    duplicate = store.append_transcript_entries(
        session["id"], first, expected_head_revision=appended["head_revision"]
    )

    assert duplicate["appended_count"] == 0
    assert duplicate["head_revision"] == appended["head_revision"]
    assert duplicate["committed_sequence"] == 1
    assert store.append_transcript_entries(session["id"], first, expected_head_revision=0) == duplicate

    with pytest.raises(AgentConflict, match="历史版本已变化"):
        store.append_transcript_entries(
            session["id"],
            [
                {"entry_id": "entry-b", "message": {"role": "assistant", "content": "新内容"}},
                {"entry_id": "entry-c", "message": {"role": "tool", "content": "工具结果"}},
            ],
            expected_head_revision=0,
        )

    page = store.list_transcript_entries(session["id"], limit=10)
    assert [item["entry_id"] for item in page["entries"]] == ["entry-a"]
    assert page["head_revision"] == appended["head_revision"]

    with pytest.raises(AgentConflict, match="原始记录 ID 已被不同内容使用"):
        store.append_transcript_entries(
            session["id"],
            [{"entry_id": "entry-a", "message": {"role": "user", "content": "改写"}}],
            expected_head_revision=appended["head_revision"],
        )

    with pytest.raises(AgentConflict, match="原始记录 ID 已被不同内容使用"):
        store.append_transcript_entries(
            session["id"],
            [
                {"entry_id": "entry-b", "message": {"role": "assistant", "content": "第一版"}},
                {"entry_id": "entry-b", "message": {"role": "assistant", "content": "第二版"}},
            ],
            expected_head_revision=appended["head_revision"],
        )

    assert [
        item["entry_id"]
        for item in store.list_transcript_entries(session["id"], limit=10)["entries"]
    ] == ["entry-a"]


def test_runtime_tool_batch_is_archived_only_by_the_active_attempt_lease(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="runtime tool result")
    turn = store.create_turn(session["id"], request_id="runtime-tool-result", prompt="查一下")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-runtime")
    assert attempt is not None
    assistant_message = {
        "role": "assistant",
        "content": [{
            "type": "toolCall",
            "id": "call-runtime",
            "name": "read_chapter",
            "arguments": {"chapter_id": "chapter-1"},
        }],
    }
    message = {
        "role": "toolResult",
        "tool_call_id": "call-runtime",
        "tool_name": "read_chapter",
        "content": [{"type": "text", "text": "原始工具结果"}],
        "details": {"chapter_id": "chapter-1"},
    }

    with pytest.raises(AgentConflict, match="agent attempt is no longer writable"):
        store.append_runtime_tool_batch(
            attempt["id"], [assistant_message, message], worker_id="worker-runtime", lease_token="stale-lease"
        )
    assert store.list_transcript_entries(session["id"], limit=10)["entries"] == []

    appended = store.append_runtime_tool_batch(
        attempt["id"], [assistant_message, message], worker_id="worker-runtime", lease_token=attempt["lease_token"]
    )
    duplicate = store.append_runtime_tool_batch(
        attempt["id"], [assistant_message, message], worker_id="worker-runtime", lease_token=attempt["lease_token"]
    )

    assert appended["appended_count"] == 2
    assert duplicate["appended_count"] == 0
    archived_batch = store.list_transcript_entries(session["id"], limit=10)["entries"]
    assistant_entry, entry = archived_batch
    assert assistant_entry["message"] == assistant_message
    assert assistant_entry["turn_id"] == turn["id"]
    assert assistant_entry["attempt_id"] == attempt["id"]
    assert assistant_entry["entry_id"].startswith(f"attempt:{attempt['id']}:tool-batch:")
    assert entry["message"] == message
    assert entry["turn_id"] == turn["id"]
    assert entry["attempt_id"] == attempt["id"]
    assert entry["tool_call_id"] == "call-runtime"
    assert entry["entry_id"].startswith(f"attempt:{attempt['id']}:tool-result:call-runtime:")

    store.finalize_success(
        attempt_id=attempt["id"],
        assistant_text="完成",
        result_history=[
            {"role": "user", "content": "查一下"},
            assistant_message,
            message,
            {"role": "assistant", "content": "完成"},
        ],
        worker_id="worker-runtime",
        lease_token=attempt["lease_token"],
        run_id=attempt["run_id"],
    )
    archive = store.list_transcript_entries(session["id"], limit=10)["entries"]
    assert sum(item["entry_id"] == assistant_entry["entry_id"] for item in archive) == 1
    assert sum(item["entry_id"] == entry["entry_id"] for item in archive) == 1
    assert sum(item["tool_call_id"] == "call-runtime" for item in archive) == 1


def test_terminal_history_is_archived_with_the_attempt_snapshot(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="large completed turn")
    turn = store.create_turn(session["id"], request_id="large-final-history", prompt="继续")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-archive")
    assert attempt is not None
    history = [
        {"role": "user", "content": "界" * 500_100},
        {"role": "assistant", "content": "完成"},
    ]

    finalized = store.finalize_success(
        attempt_id=attempt["id"],
        assistant_text="完成",
        result_history=history,
        worker_id="worker-archive",
        lease_token=attempt["lease_token"],
        run_id=attempt["run_id"],
        assistant_event_payload={"text": "完成"},
    )

    assert finalized["turn"]["message_history"] == history
    assert store.get_attempt(attempt["id"])["result_history"] == history
    assert store.get_session(session["id"])["message_history"] == history
    stored_attempt = store.get_attempt(attempt["id"])
    assert stored_attempt["transcript_snapshot_id"]
    snapshot = store.get_transcript_snapshot(session["id"], stored_attempt["transcript_snapshot_id"])
    assert snapshot["source_turn_id"] == turn["id"]
    assert snapshot["source_attempt_id"] == attempt["id"]
    archive = store.list_transcript_entries(
        session["id"], snapshot_id=snapshot["snapshot_id"], limit=10
    )
    assert [item["message"] for item in archive["entries"]] == history


def test_save_attempt_history_archives_large_history_without_fixed_character_limit(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="large saved attempt history")
    turn = store.create_turn(session["id"], request_id="large-saved-attempt", prompt="继续")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-save-history")
    assert attempt is not None
    history = [
        {"role": "user", "content": "界" * 500_100},
        {"role": "assistant", "content": "未终结的完整回复"},
    ]

    saved = store.save_attempt_history(attempt["id"], result_history=history)

    assert saved["result_history"] == history
    assert saved["transcript_snapshot_id"]
    snapshot = store.get_transcript_snapshot(session["id"], saved["transcript_snapshot_id"])
    assert snapshot["source_turn_id"] == turn["id"]
    assert snapshot["source_attempt_id"] == attempt["id"]
    archive = store.list_transcript_entries(
        session["id"], snapshot_id=snapshot["snapshot_id"], limit=10
    )
    assert [item["message"] for item in archive["entries"]] == history


def test_version_15_database_gains_archive_schema_idempotently(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="pre-archive session")
    store.update_session_history(
        session["id"], [{"role": "user", "content": "升级前的原文"}]
    )
    with store._connect() as connection:  # noqa: SLF001 - simulate a v15 project database
        connection.execute("DROP TABLE agent_v2_transcript_chunks")
        connection.execute("DROP TABLE agent_v2_transcript_snapshots")
        connection.execute("DROP TABLE agent_v2_transcript_entries")
        connection.execute("DROP TABLE agent_v2_context_compression_revisions")
        connection.execute("DROP TABLE IF EXISTS agent_v2_submissions")
        connection.execute("DROP INDEX idx_agent_v2_context_compressions_retry_source")
        connection.execute("ALTER TABLE agent_v2_context_compressions DROP COLUMN retry_of_operation_id")
        connection.execute("ALTER TABLE agent_v2_event_state DROP COLUMN context_state_json")
        connection.execute("UPDATE agent_v2_schema_meta SET schema_version = 15 WHERE id = 1")
        connection.execute("DROP TABLE IF EXISTS agent_v2_child_runs")
        # v24 的溯源列同样属于「那个版本不可能有」的东西：留着它，preflight 会正确地拒绝这份
        # 自相矛盾的输入，被测的迁移链就跑不到。
        segment_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_draft_segments")'
            ).fetchall()
        }
        for column in ("turn_id", "attempt_id", "operation_id"):
            if column in segment_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_draft_segments DROP COLUMN {column}"
                )
        draft_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_drafts")'
            ).fetchall()
        }
        # 先拆掉依赖这一列的索引，否则 SQLite 会拒绝 DROP COLUMN
        # （error in index idx_agent_v2_chapter_drafts_task after drop column）。
        connection.execute("DROP INDEX IF EXISTS idx_agent_v2_chapter_drafts_task")
        for column in ("writing_task_id", "draft_version"):
            if column in draft_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_drafts DROP COLUMN {column}"
                )

    reopened = _store(tmp_path)
    assert AgentStore.get_agent_schema_version(reopened.story_store) == AGENT_SCHEMA_VERSION
    with reopened._connect() as connection:  # noqa: SLF001 - verify the additive retry lineage migration
        compression_columns = {
            str(row[1]) for row in connection.execute(
                'PRAGMA table_info("agent_v2_context_compressions")'
            ).fetchall()
        }
    assert "retry_of_operation_id" in compression_columns
    archived = reopened.list_transcript_entries(session["id"], limit=10)
    assert archived["entries"][0]["message"] == {"role": "user", "content": "升级前的原文"}
    assert reopened.get_session(session["id"])["message_history"] == [
        {"role": "user", "content": "升级前的原文"}
    ]

    reopened_again = _store(tmp_path)
    assert AgentStore.get_agent_schema_version(reopened_again.story_store) == AGENT_SCHEMA_VERSION
    assert reopened_again.list_transcript_entries(session["id"], limit=10)["committed_sequence"] == 1


def test_large_waiting_history_keeps_the_approval_and_raw_snapshot(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="large approval history")
    turn = store.create_turn(session["id"], request_id="large-waiting-history", prompt="继续")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-waiting")
    assert attempt is not None
    history = [
        {"role": "user", "content": "界" * 500_100},
        {"role": "tool", "tool_call_id": "call-approval", "content": "待审批"},
    ]
    args = {"subject": "ent-1", "predicate": "现状", "object": "练气三层"}

    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "interaction_id": "interaction-large-history",
                    "tool_call_id": "call-approval",
                    "tool_name": "write_material_change",
                    "args": args,
                }
            ],
        },
        result_history=history,
        worker_id="worker-waiting",
        lease_token=attempt["lease_token"],
    )

    stored_attempt = store.get_attempt(attempt["id"])
    approval = store.get_interaction("interaction-large-history")
    assert waiting["status"] == "waiting_user"
    assert stored_attempt["result_history"] == history
    assert stored_attempt["transcript_snapshot_id"]
    assert approval["args"] == args
    archive = store.list_transcript_entries(
        session["id"], snapshot_id=stored_attempt["transcript_snapshot_id"], limit=10
    )
    assert [item["message"] for item in archive["entries"]] == history


@pytest.mark.parametrize("archived_prefix_count", [0, 588, 1001])
def test_large_waiting_checkpoint_rehydrates_messages_from_snapshot_after_restart(tmp_path, archived_prefix_count):
    store = _store(tmp_path)
    session = store.create_session(title="large checkpoint")
    turn = store.create_turn(session["id"], request_id="large-checkpoint", prompt="继续")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-checkpoint")
    assert attempt is not None

    if archived_prefix_count:
        store.append_transcript_entries(
            session["id"],
            [
                {"entry_id": f"prefix-{index}", "message": {"role": "user", "content": f"Earlier {index}"}}
                for index in range(archived_prefix_count)
            ],
        )

    args = {"subject": "ent-1", "predicate": "现状", "object": "练气三层"}
    tool_call = ToolCall(id="call-large", name="write_material_change", arguments=args)
    history = [
        UserMessage(content=[TextContent(text="界" * 500_100)]),
        AssistantMessage(content=[tool_call], stop_reason=StopReason.TOOL_USE),
        ToolResultMessage(
            tool_call_id=tool_call.id,
            tool_name=tool_call.name,
            content=[TextContent(text="等待审批")],
            details={"storyide_suspend": True, "kind": "approval"},
        ),
    ]
    message_json = [message_to_json(message) for message in history]
    tool_call_json = message_json[1]["content"][0]
    args_hash = hashlib.sha256(
        json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    checkpoint = {
        "schema_version": 1,
        "engine_id": "storyide-agent-core",
        "outcome_status": "suspended",
        "payload": {
            "run_id": attempt["run_id"],
            "detail": "",
            "side_effect_evidence": {},
            "messages": message_json,
            "tool_calls": [tool_call_json],
            "executed_tool_call_ids": [],
            "unexecuted_tool_call_ids": [tool_call.id],
            "pending_interactions": [
                {
                    "interaction_id": "interaction-large-checkpoint",
                    "tool_call_id": tool_call.id,
                    "tool_name": tool_call.name,
                    "args_hash": args_hash,
                    "target_version": "rev-1",
                }
            ],
            "config_fingerprint": "config-v1",
            "tools_fingerprint": "tools-v1",
            "instructions_fingerprint": "instructions-v1",
            "policy_fingerprint": "policy-v1",
        },
    }

    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "interaction_id": "interaction-large-checkpoint",
                    "tool_call_id": tool_call.id,
                    "tool_name": tool_call.name,
                    "args": args,
                    "target_version": "rev-1",
                }
            ],
        },
        result_history=message_json,
        checkpoint=checkpoint,
        worker_id="worker-checkpoint",
        lease_token=attempt["lease_token"],
    )

    reopened = _store(tmp_path)
    stored_attempt = reopened.get_attempt(attempt["id"])
    approval = reopened.get_interaction("interaction-large-checkpoint")
    record = reopened.load_checkpoint_record(turn["id"])
    assert stored_attempt is not None and stored_attempt["status"] == "waiting_user"
    assert approval is not None and approval["args"] == args
    assert approval["args_hash"] == args_hash
    assert record is not None
    assert record["payload"]["transcript_ref"]["snapshot_id"] == stored_attempt["transcript_snapshot_id"]
    assert record["payload"]["messages"] == message_json
    assert record["payload"]["executed_tool_call_ids"] == []
    assert record["payload"]["unexecuted_tool_call_ids"] == [tool_call.id]
    assert record["payload"]["pending_interactions"][0] == {
        "interaction_id": "interaction-large-checkpoint",
        "tool_call_id": tool_call.id,
        "tool_name": tool_call.name,
        "args_hash": args_hash,
        "target_version": "rev-1",
    }
    restored = from_record(record)
    assert [message_to_json(message) for message in restored.messages] == message_json
    assert restored.pending_interactions[0].args_hash == approval["args_hash"]
    assert restored.pending_interactions[0].target_version == "rev-1"


def test_chunk_write_failure_rolls_back_the_whole_transcript_batch(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="atomic transcript write")
    with store._connect() as connection:  # noqa: SLF001 - inject one local failure point
        connection.execute(
            """CREATE TRIGGER fail_second_transcript_chunk
            BEFORE INSERT ON agent_v2_transcript_chunks
            WHEN NEW.chunk_index = 1
            BEGIN SELECT RAISE(ABORT, 'injected chunk failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected chunk failure"):
        store.append_transcript_entries(
            session["id"],
            [
                {"entry_id": "entry-before-large", "message": {"role": "user", "content": "先写"}},
                {"entry_id": "entry-large", "message": {"role": "tool", "content": "x" * 150_000}},
            ],
            expected_head_revision=0,
        )

    with store._connect() as connection:  # noqa: SLF001
        connection.execute("DROP TRIGGER fail_second_transcript_chunk")
    page = store.list_transcript_entries(session["id"], limit=10)
    assert page["entries"] == []
    assert page["head_revision"] == 0
    assert page["committed_sequence"] == 0


def test_large_retry_continue_keeps_saved_tool_history_without_queue_size_rejection(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="large retry continuation")
    turn = store.create_turn(session["id"], request_id="large-retry-continue", prompt="继续")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-retry")
    assert first is not None
    history = [
        {"role": "user", "content": "继续"},
        {
            "role": "toolResult",
            "tool_call_id": "call-large-result",
            "tool_name": "read_chapter",
            "content": [{"type": "text", "text": "界" * 180_000}],
        },
        {
            "role": "assistant",
            "content": [],
            "stop_reason": "error",
            "error_message": "provider_context_overflow: injected refusal",
        },
    ]
    store.finalize_terminal(
        attempt_id=first["id"],
        status="failed",
        error_code="provider_context_overflow",
        error_message="模型上下文超限",
        worker_id="worker-retry",
        lease_token=first["lease_token"],
        result_history=history,
    )

    continuation = store.create_retry_attempt(turn["id"], trigger="retry_continue")

    assert continuation["retry_of_attempt_id"] == first["id"]
    assert continuation["base_history"] == history[:-1]
