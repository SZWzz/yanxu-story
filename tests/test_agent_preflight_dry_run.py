"""HA04 的 dry-run 报告：**Agent 库**也要有，而且要证明它一个字节都没写。

`preflight_upgrade` 早就会在临时副本上模拟 story 库的迁移并比对源库摘要 —— 但临时副本里
**没有 Agent 库**：旧会话的 transcript 迁移会动什么、有没有解不开的旧历史、`outcome_unknown`
的回合还在不在，报告里一个字都没有。这一格把它补上，并钉住三条：

* 只动副本：源 `agent.sqlite3` 的 sha256 在演练前后一致；
* 报告说的是真的：待迁移的旧会话会被列出来、模拟迁移条数对得上、终态直方图不变；
* 可重入 + 该阻塞就阻塞：同一份库连跑两次得到同一份报告；旧历史解不开时明确进
  `manual_review`（而不是当成"没有旧历史"）。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from backend.agent_store import AgentStore
from backend.schema_versions import AGENT_SCHEMA_VERSION
from backend.story_state import StoryStateStore
from backend.upgrade import preflight_upgrade

#: 旧引擎落进 `agent_v2_sessions.message_history_json` 的形状（pydantic-ai 时代的 parts 列表）。
LEGACY_HISTORY_JSON = json.dumps(
    [
        {
            "kind": "request",
            "instructions": "StoryIDE assistant",
            "parts": [{"part_kind": "user-prompt", "content": "0.6.0 之前的一次提问"}],
        },
        {
            "kind": "response",
            "parts": [{"part_kind": "text", "content": "0.6.0 之前的一次回答"}],
        },
    ],
    ensure_ascii=False,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seed(tmp_path, *, legacy_json: str = LEGACY_HISTORY_JSON, unknown_turn: bool = True):
    """造一份带旧数据的库：一个待迁移的旧会话（+ 可选一个 outcome_unknown 回合）。"""

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="ask")
    if unknown_turn:
        turn = journal.create_turn(session["id"], request_id="old-unknown", prompt="发布今天的更新")
        attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="old-worker")
        assert attempt is not None
        journal.create_operation(
            operation_id="op-old-unknown",
            turn_id=turn["id"],
            attempt_id=attempt["id"],
            tool_call_id="call-old",
            tool_name="write_chapter",
            args_hash="sha256:old-args",
            status="outcome_unknown",
            preview={"operation": "write_chapter", "operation_id": "op-old-unknown"},
        )
        journal.finalize_terminal(
            attempt_id=attempt["id"],
            status="outcome_unknown",
            error_code="provider_timeout",
            error_message="结果未知：模型在写入窗口内断开",
            worker_id="old-worker",
            lease_token=attempt["lease_token"],
        )
    with sqlite3.connect(story.agent_db_path) as connection:
        connection.execute(
            "UPDATE agent_v2_sessions SET message_history_json = ?, transcript_legacy_migrated = 0 "
            "WHERE id = ? AND project_id = ?",
            (legacy_json, session["id"], "alpha"),
        )
    return story, journal, session


def test_the_dry_run_reports_what_would_change_and_writes_nothing(tmp_path):
    story, _journal, session = _seed(tmp_path)
    agent_database = Path(story.agent_db_path)
    before = _sha256(agent_database)

    report = preflight_upgrade(tmp_path, project_id="alpha")

    agent = report["agent"]
    assert agent["present"] is True
    assert agent["status"] == "upgrade_required", agent
    # Agent schema 版本报的是 `agent_v2_schema_meta` 那一行，不是 `PRAGMA user_version`（恒为 0）。
    assert agent["schema_version_before"] == agent["schema_version_after"] == AGENT_SCHEMA_VERSION
    assert agent["schema_version_expected"] == AGENT_SCHEMA_VERSION
    assert agent["legacy_sessions_pending_before"] == 1
    assert agent["legacy_sessions_pending_after"] == 0
    assert [item["session_id"] for item in agent["simulated_migrations"]] == [session["id"]]
    assert agent["simulated_migrations"][0]["migrated_count"] >= 1
    assert agent["legacy_undecodable_sessions"] == []
    # 旧历史是非空副本 → 迁移按设计把它标成 incomplete（不谎称完整），这不是阻塞。
    assert agent["legacy_history_incomplete"] == 1
    assert agent["blocked_reason"] == ""
    # 终态不会被这次演练改写（unknown 不复活、也不被重领）。
    assert agent["turn_status_counts_before"] == agent["turn_status_counts_after"]
    assert agent["turn_status_counts_before"].get("outcome_unknown") == 1

    assert agent["source_sha256_before"] == agent["source_sha256_after"]
    assert _sha256(agent_database) == before, "dry-run 动了源 Agent 库"
    assert report["source_sha256_before"] == report["source_sha256_after"], "dry-run 动了源 story 库"


def test_the_dry_run_is_reentrant(tmp_path):
    _seed(tmp_path)
    first = preflight_upgrade(tmp_path, project_id="alpha")["agent"]
    second = preflight_upgrade(tmp_path, project_id="alpha")["agent"]
    assert _comparable(first) == _comparable(second), (first, second)
    assert first["legacy_sessions_pending_before"] == 1, "第二次跑之前源库也没被写过"


def _comparable(agent: dict) -> dict:
    """去掉只反映\"这次跑\"的字段，剩下必须逐项相同。"""

    return {key: value for key, value in agent.items() if key != "simulated_migrations"} | {
        "simulated_migrations": [
            {k: v for k, v in item.items()} for item in agent["simulated_migrations"]
        ]
    }


def test_an_undecodable_legacy_history_blocks_instead_of_passing_as_empty(tmp_path):
    """解不开的旧历史必须明确阻塞 —— 迁移只会把它标成 migrated、条数 0，看着像"没事"。"""

    _seed(tmp_path, legacy_json="{这不是 JSON 数组")
    report = preflight_upgrade(tmp_path, project_id="alpha")
    agent = report["agent"]
    assert agent["status"] == "manual_review", agent
    assert agent["blocked_reason"] == "legacy_history_undecodable"
    assert len(agent["legacy_undecodable_sessions"]) == 1
    assert report["status"] == "manual_review"
    assert "legacy_history_undecodable" in report["reason"]


def test_a_vault_without_an_agent_database_says_so_instead_of_guessing(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)  # 先让它落地，再删掉：证的是“没有 Agent 库”这一支
    Path(story.agent_db_path).unlink()
    report = preflight_upgrade(tmp_path, project_id="alpha")
    assert report["agent"]["present"] is False
    assert report["agent"]["status"] == "not_present"
