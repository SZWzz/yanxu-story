"""0.6.0 P09 第 2 片：envelope 落库 + 按会话绑定引擎。

codec（第 1 片）是纯函数；这一片把它接到库里，接的是三件容易做错的事：

* **迁移不许动旧原文**。§5.3 要「不清库、旧原文保留用于核对」，所以 envelope 是新表里的
  一份派生数据，`message_history_json` 一个字节都不改；两遍迁移要么逐字节等价，要么整行跳过。
* **阻塞是记下来的状态，不是抛出去的异常**。批量迁移遇到一格不安全，剩下的会话还得继续迁；
  那一格要留下 `blocked` + 原因，让 UI/运维能数清楚「还有几个没迁、为什么」。
* **一个会话只跟一个引擎**，绑上就不改；失败不许把会话换到另一个引擎重跑（计划 §5.3 倒数第 2 条）。
  这条守卫放在库里，是因为「不自动切换」最怕的就是有人在服务层写一句 `except: 换引擎重试`。
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from pydantic import BaseModel

from backend.agent_runtime.envelope import ENGINE_ID
from backend.agent_runtime.history import (
    HISTORY_SCHEMA_VERSION,
    LEGACY_SOURCE_ENGINE,
    migrate_sessions,
)
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import AgentToolContext
from backend.story_state import StoryStateStore

# 默认读**可提交副本**（原件不进版本库）：见 `test_history_codec.py` 里同一段注释。
FIXTURES = (Path(os.environ["STORYIDE_FIXTURE_DIR"]).expanduser()
            if os.environ.get("STORYIDE_FIXTURE_DIR")
            else Path(__file__).resolve().parents[2] / "docs" / "implementation" / "fixtures-for-commit" / "p01-history")


class _NoArgs(BaseModel):
    pass


def _store(tmp_path) -> tuple[AgentStore, StoryStateStore]:
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    return AgentStore(story_store), story_store


def _legacy_session(journal, story_store, *, history: list, pending_json: str = "") -> tuple[str, str, str]:
    """造一个「长得像旧引擎跑过」的会话：session + turn + attempt + 历史，全部走真实列。"""
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id=f"legacy-{session['id'][:12]}", prompt="旧引擎的问题")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker-legacy")
    with journal._connect() as connection:  # noqa: SLF001 - 直接写旧列，模拟旧库形状
        connection.execute(
            "UPDATE agent_v2_sessions SET message_history_json = ? WHERE id = ? AND project_id = ?",
            (json.dumps(history, ensure_ascii=False), session["id"], journal.project_id),
        )
        connection.execute(
            "UPDATE agent_v2_turns SET pending_json = ? WHERE id = ? AND project_id = ?",
            (pending_json, turn["id"], journal.project_id),
        )
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'waiting_user', lease_token = NULL WHERE id = ?",
            (claimed["id"],),
        )
    return str(session["id"]), str(turn["id"]), str(claimed["id"])


LEGACY_HISTORY = [
    {
        "kind": "request",
        "instructions": "旧引擎系统提示",
        "parts": [{"part_kind": "user-prompt", "content": "写一句"}],
    },
    {
        "kind": "response",
        "parts": [{"part_kind": "text", "content": "写完"}],
        "usage": {"input_tokens": 3, "output_tokens": 1, "cost": None},
        "provider_response_id": "wire-1",
    },
]


# --- envelope 落库 ------------------------------------------------------------


def test_a_migrated_session_reads_back_its_envelope_after_a_restart(tmp_path):
    journal, _story = _store(tmp_path)
    session_id, _turn, _attempt = _legacy_session(journal, _story, history=LEGACY_HISTORY)

    summary = migrate_sessions(journal)
    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    record = reopened.load_history_envelope(session_id)

    assert summary.migrated == 1 and summary.blocked == 0
    assert record is not None
    assert record["schema_version"] == HISTORY_SCHEMA_VERSION
    assert record["source_engine"] == LEGACY_SOURCE_ENGINE
    assert record["engine_id"] == ENGINE_ID
    assert record["status"] == "migrated"
    payload = json.loads(record["payload_json"])
    assert [message["role"] for message in payload["messages"]] == ["system", "user", "assistant"]


def test_migrating_twice_writes_one_row_and_touches_nothing_the_second_time(tmp_path):
    """「增量幂等」：第二遍既不多出行，也不该重写没变的那行（写一次就是给备份与热复制添噪）。"""
    journal, _story = _store(tmp_path)
    session_id, _turn, _attempt = _legacy_session(journal, _story, history=LEGACY_HISTORY)

    migrate_sessions(journal)
    first = dict(journal.load_history_envelope(session_id))
    second_pass = migrate_sessions(journal)
    second = dict(journal.load_history_envelope(session_id))

    # `skipped` 只留给「压根没有旧状态」的会话；这一格是「重算了但没变化」。
    assert second_pass.migrated == 1 and second_pass.changed == 0 and second_pass.blocked == 0
    assert first["payload_json"] == second["payload_json"]
    assert first["updated_at"] == second["updated_at"], "没变就别动 updated_at —— 它是对账「哪些真被重算过」的凭据"
    with journal._connect() as connection:  # noqa: SLF001
        rows = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_history_envelopes WHERE session_id = ?", (session_id,)
        ).fetchone()[0]
    assert rows == 1


def test_the_legacy_history_row_is_left_byte_identical(tmp_path):
    """§5.3「不清库、旧原文保留用于核对」：envelope 是派生数据，不是替代品。"""
    journal, story = _store(tmp_path)
    session_id, _turn, _attempt = _legacy_session(journal, story, history=LEGACY_HISTORY)
    with journal._connect() as connection:  # noqa: SLF001
        before = connection.execute(
            "SELECT message_history_json FROM agent_v2_sessions WHERE id = ?", (session_id,)
        ).fetchone()[0]

    migrate_sessions(journal)
    migrate_sessions(journal)
    with journal._connect() as connection:  # noqa: SLF001
        after = connection.execute(
            "SELECT message_history_json FROM agent_v2_sessions WHERE id = ?", (session_id,)
        ).fetchone()[0]

    assert after == before


def test_reading_a_session_after_migration_still_sees_the_legacy_history(tmp_path):
    """读一份迁移过的会话不该依赖 envelope：新表只增不改，旧路径不许因此变红。"""
    journal, story = _store(tmp_path)
    session_id, _turn, _attempt = _legacy_session(journal, story, history=LEGACY_HISTORY)
    session_before = dict(journal.migration_inputs(session_id)["session"])

    migrate_sessions(journal)

    session_after = dict(journal.migration_inputs(session_id)["session"])
    assert json.loads(session_after["message_history_json"]) == json.loads(session_before["message_history_json"])
    assert journal.load_history_envelope(session_id) is not None, "派生数据在另一张表里，不替换原文"


def test_an_unaccounted_write_blocks_that_session_and_the_batch_continues(tmp_path):
    """一格不安全不是一场事故：那行记 blocked + 原因，别的会话继续迁。"""
    journal, story = _store(tmp_path)
    blocked_session, blocked_turn, blocked_attempt = _legacy_session(journal, story, history=LEGACY_HISTORY)
    ok_session, _turn2, _attempt2 = _legacy_session(journal, story, history=LEGACY_HISTORY)
    journal.create_operation(
        operation_id="op-crashed",
        turn_id=blocked_turn,
        attempt_id=blocked_attempt,
        tool_call_id="call-crashed",
        tool_name="write_file",
        args_hash="sha",
        status="outcome_unknown",
    )

    summary = migrate_sessions(journal)

    assert summary.total == 2 and summary.blocked == 1 and summary.migrated == 1
    record = journal.load_history_envelope(blocked_session)
    assert record["status"] == "blocked"
    assert "unknown_operation" in record["reason"], record["reason"]
    ok_record = journal.load_history_envelope(ok_session)
    assert ok_record["status"] == "migrated", "一个坏会话不该把批处理带崩"


def test_a_pending_batch_without_its_projection_is_recorded_blocked(tmp_path):
    journal, story = _store(tmp_path)
    session_id, turn_id, attempt_id = _legacy_session(journal, story, history=[])
    with journal._connect() as connection:  # noqa: SLF001
        connection.execute(
            """
            INSERT INTO agent_v2_interactions
            (id, batch_id, project_id, session_id, turn_id, attempt_id, tool_call_id, tool_name,
             args_json, args_hash, preview_json, kind, status, version, created_at)
            VALUES ('i-1','b-1',?,?,?,?,'call-ghost','write_file','{"path":"a"}','h','{}','approval','pending',1,'2026-01-01T00:00:00+00:00')
            """,
            (journal.project_id, session_id, turn_id, attempt_id),
        )

    summary = migrate_sessions(journal)

    record = journal.load_history_envelope(session_id)
    assert summary.blocked == 1
    assert "missing_pending_batch" in record["reason"]
    assert record["status"] == "blocked"
    assert json.loads(record["payload_json"])["messages"] == [], "阻塞不许产出半份 envelope 消息"


def test_a_session_with_nothing_legacy_is_not_migrated(tmp_path):
    """新会话没有旧历史：给它写一行 envelope 是在伪造一次迁移记录。"""
    journal, _story = _store(tmp_path)
    session = journal.create_session()

    summary = migrate_sessions(journal)

    assert summary.total == 1 and summary.skipped == 1 and summary.migrated == 0
    assert journal.load_history_envelope(str(session["id"])) is None


def test_an_envelope_carries_only_the_two_states_the_codec_can_prove(tmp_path):
    """`status` 是第 3 片切引擎的判据：一个拼错的 `migrate` 会变成「这个会话没人管」。"""
    journal, _story = _store(tmp_path)
    session = journal.create_session()

    with pytest.raises(ValueError, match="未知 envelope 状态"):
        journal.save_history_envelope(
            session_id=str(session["id"]), schema_version=1, source_engine="pydantic-ai",
            engine_id="storyide-agent-core", status="migrate", reason="", payload={},
        )


def test_an_envelope_says_which_engine_it_came_from(tmp_path):
    """`source_engine` 与 `engine` 共用一份引擎名单：第二份拼写只会和第一份漂移。"""
    journal, _story = _store(tmp_path)
    session = journal.create_session()

    with pytest.raises(AgentConflict, match="未知引擎"):
        journal.save_history_envelope(
            session_id=str(session["id"]), schema_version=1, source_engine="legacy-v1",
            engine_id="storyide-agent-core", status="migrated", reason="", payload={},
        )


def test_an_envelope_without_a_schema_version_cannot_be_migrated(tmp_path):
    journal, _story = _store(tmp_path)
    session = journal.create_session()

    with pytest.raises(ValueError, match="schema_version"):
        journal.save_history_envelope(
            session_id=str(session["id"]), schema_version=0, source_engine="pydantic-ai",
            engine_id="storyide-agent-core", status="migrated", reason="", payload={},
        )


# --- 按会话绑定引擎 -----------------------------------------------------------


def test_a_legacy_session_reads_as_the_old_engine_without_being_rewritten(tmp_path):
    journal, story = _store(tmp_path)
    session_id, _turn, _attempt = _legacy_session(journal, story, history=LEGACY_HISTORY)

    assert journal.session_engine(session_id) == LEGACY_SOURCE_ENGINE
    with journal._connect() as connection:  # noqa: SLF001
        stored = connection.execute("SELECT engine FROM agent_v2_sessions WHERE id = ?", (session_id,)).fetchone()[0]
    assert stored == "", "读出来的推导不许顺手写回库里"


def test_engine_binding_is_write_once_and_refuses_a_switch(tmp_path):
    journal, _story = _store(tmp_path)
    session = journal.create_session()
    session_id = str(session["id"])

    journal.bind_session_engine(session_id, engine=ENGINE_ID)
    again = journal.bind_session_engine(session_id, engine=ENGINE_ID)

    assert again["engine"] == ENGINE_ID
    assert journal.session_engine(session_id) == ENGINE_ID
    with pytest.raises(AgentConflict, match="不换引擎"):
        journal.bind_session_engine(session_id, engine=LEGACY_SOURCE_ENGINE)
    assert journal.session_engine(session_id) == ENGINE_ID, "被拒的换绑必须留下原值：失败之后换引擎重跑就是计划禁止的那件事"


def test_only_the_two_known_engines_can_be_bound(tmp_path):
    journal, _story = _store(tmp_path)
    session = journal.create_session()

    with pytest.raises(AgentConflict, match="未知引擎"):
        journal.bind_session_engine(str(session["id"]), engine="some-other-loop")


def test_binding_survives_a_restart_and_a_reopened_store(tmp_path):
    journal, story = _store(tmp_path)
    session = journal.create_session()
    journal.bind_session_engine(str(session["id"]), engine=ENGINE_ID)

    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))

    assert reopened.session_engine(str(session["id"])) == ENGINE_ID


# --- core 中立历史的落库面（3b 第 2 步） ---------------------------------------


def test_core_history_round_trips_through_the_neutral_shape(tmp_path):
    from backend.agent_core.types import AssistantMessage, TextContent, UserMessage
    from backend.agent_runtime.history import core_history_json, core_history_objects

    messages = [
        UserMessage(content="写一句"),
        AssistantMessage(content=[TextContent(text="写完")]),
    ]

    raw = core_history_json(messages)

    assert [item["role"] for item in raw] == ["user", "assistant"]
    assert raw[1]["content"][0]["type"] == "text"
    restored = core_history_objects(raw)
    assert [type(m) for m in restored] == [UserMessage, AssistantMessage]


def test_core_history_refuses_shapes_it_cannot_read(tmp_path):
    from backend.agent_runtime.history import MigrationBlocked, core_history_objects

    with pytest.raises(MigrationBlocked, match="unknown_history_shape"):
        core_history_objects(["一个字符串不是一格历史"])


def test_bounded_core_history_cuts_only_at_user_boundaries():
    from backend.agent_core.types import TextContent, ToolResultMessage, UserMessage
    from backend.agent_runtime.history import bounded_core_history

    rounds = [
        [
            UserMessage(content=f"第 {index} 问"),
            ToolResultMessage(tool_call_id=f"call-{index}", tool_name="read_file",
                              content=[TextContent(text="x" * 400)]),
        ]
        for index in range(4)
    ]
    flat = [item for group in rounds for item in group]

    trimmed = bounded_core_history(flat, max_chars=1_000)

    assert trimmed, "裁太狠把整份历史裁光也是丢数据"
    assert [item["role"] for item in trimmed].count("user") == len(trimmed) // 2
    # 每份留下的历史都以 user 开头：中间切会留下没有对应 toolCall 的 toolResult。
    for index in range(0, len(trimmed), 2):
        assert trimmed[index]["role"] == "user"
        assert trimmed[index + 1]["role"] == "toolResult"
    assert len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":"))) <= 1_000


def test_bounded_core_history_drops_everything_rather_than_an_orphan_tail():
    from backend.agent_core.types import TextContent, ToolResultMessage
    from backend.agent_runtime.history import bounded_core_history

    orphan = [ToolResultMessage(tool_call_id="call-x", tool_name="read_file",
                                content=[TextContent(text="y" * 200)])]

    assert bounded_core_history(orphan, max_chars=50) == []
