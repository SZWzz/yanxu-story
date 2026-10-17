"""HA04 演练：合成旧库重开两次、旧终态不被复活、坏格式明确阻塞。

接入 harness 0.2.0a1 **没有**改变宿主的持久格式：harness 自己的 `storage.SCHEMA_VERSION`
两版都是 1，宿主的 Agent schema 由 `backend/schema_versions.py` 决定、本次没动，宿主也不把包的
Run record 落进项目库（它用自己的 checkpoint envelope）。所以这一格要证的不是“换了格式怎么迁”，
而是三件与换版无关、却正是验收要的历史事实：

* **可重入**：同一个库连开两次不留第二份痕迹，迁移表与终态一个字节都不变；
* **不复活**：`outcome_unknown` 的回合不会因为重开而变回 queued、也不会被再次领取；
* **不猜读**：版本超出可理解范围的 checkpoint 报出可诊断的阻塞，而不是被当成空状态重置。

全部在 `tmp_path` 合成分开，不碰真实 `data/.storyide/`。
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from backend.agent_runtime.checkpoint import MAX_KNOWN_SCHEMA_VERSION, load_checkpoint
from backend.agent_runtime.envelope import ENGINE_ID, HostOutcome
from backend.agent_store import AgentConflict, AgentStore
from backend.story_state import StoryStateStore


def _migration_rows(database) -> list[tuple[str, str, str]]:
    with sqlite3.connect(database) as connection:
        return [
            (str(key), str(status), str(digest or ""))
            for key, status, digest in connection.execute(
                "SELECT migration_key, status, source_sha256 FROM agent_db_migrations "
                "ORDER BY migration_key"
            )
        ]


def _turn_statuses(journal: AgentStore, turn_ids: list[str]) -> dict[str, str]:
    return {turn_id: str((journal.get_turn(turn_id) or {}).get("status") or "") for turn_id in turn_ids}


def _attempt_statuses(journal: AgentStore, turn_id: str) -> list[tuple[str, str]]:
    return [(str(row.get("id") or ""), str(row.get("status") or "")) for row in journal.list_attempts(turn_id)]


def _build_synthetic_library(tmp_path):
    """造一份“换版前”形状的库：一个 unknown 回合、一个 completed 回合、一张待审批卡。"""

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)

    session = journal.create_session(authorization_mode="ask")

    unknown_turn = journal.create_turn(session["id"], request_id="old-unknown", prompt="发布今天的更新")
    unknown_attempt = journal.claim_attempt(unknown_turn["current_attempt_id"], worker_id="old-worker")
    assert unknown_attempt is not None
    journal.create_operation(
        operation_id="op-old-unknown",
        turn_id=unknown_turn["id"],
        attempt_id=unknown_attempt["id"],
        tool_call_id="call-old",
        tool_name="write_chapter",
        args_hash="sha256:old-args",
        status="outcome_unknown",
        preview={"operation": "write_chapter", "operation_id": "op-old-unknown"},
    )
    journal.finalize_terminal(
        attempt_id=unknown_attempt["id"],
        status="outcome_unknown",
        error_code="provider_timeout",
        error_message="结果未知：模型在写入窗口内断开",
        worker_id="old-worker",
        lease_token=unknown_attempt["lease_token"],
    )

    done_turn = journal.create_turn(session["id"], request_id="old-done", prompt="写一个提纲")
    done_attempt = journal.claim_attempt(done_turn["current_attempt_id"], worker_id="old-worker")
    assert done_attempt is not None
    journal.finalize_success(
        attempt_id=done_attempt["id"],
        assistant_text="提纲已经写好。",
        result_history=[],
        worker_id="old-worker",
        lease_token=done_attempt["lease_token"],
    )

    # 第三笔：一张挂着的审批卡（它自己占一个回合 —— 挂起与终态不能落在同一次尝试上）。
    waiting_turn = journal.create_turn(session["id"], request_id="old-waiting", prompt="换掉这一段")
    waiting_attempt = journal.claim_attempt(waiting_turn["current_attempt_id"], worker_id="old-worker")
    assert waiting_attempt is not None
    journal.persist_deferred_interaction(
        turn_id=waiting_turn["id"],
        attempt_id=waiting_attempt["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "tool_call_id": "call-waiting",
                    "tool_name": "write_chapter",
                    "args": {"chapter_id": "chapter-1", "content": "旧稿"},
                    "preview": {"operation": "write_chapter", "operation_id": "op-old-waiting"},
                }
            ],
            "batch_id": "batch-old",
            "version": 1,
        },
        result_history=[],
    )
    return story, journal, session, unknown_turn, done_turn, waiting_turn


def test_a_synthetic_library_reopens_twice_without_reviving_or_rewriting(tmp_path):
    story, journal, session, unknown_turn, done_turn, waiting_turn = _build_synthetic_library(tmp_path)
    database = story.agent_db_path
    assert database.is_file(), "夹具没建出 Agent 数据库，这一格等于没测"

    turn_ids = [unknown_turn["id"], done_turn["id"], waiting_turn["id"]]
    before = {
        "turns": _turn_statuses(journal, turn_ids),
        "attempts": {turn_id: _attempt_statuses(journal, turn_id) for turn_id in turn_ids},
        "migrations": _migration_rows(database),
        "interactions": len(journal.list_interactions(waiting_turn["id"], include_resolved=False)),
    }
    assert before["turns"][unknown_turn["id"]] == "outcome_unknown", (
        "夹具的终态没落成 outcome_unknown，后面的断言就失去意义"
    )
    assert before["interactions"] == 1, "待审批卡没落成持久事实，重开之后就没什么可验的"

    # 连开两次：每次都是新对象、新连接，走的是与真实重启同一条打开路径。
    reopenings = []
    for _ in range(2):
        reopened_story = StoryStateStore(tmp_path, project_id="alpha")
        reopened = AgentStore(reopened_story)
        reopenings.append(
            {
                "turns": _turn_statuses(reopened, turn_ids),
                "attempts": {turn_id: _attempt_statuses(reopened, turn_id) for turn_id in turn_ids},
                "migrations": _migration_rows(reopened_story.agent_db_path),
                "interactions": len(reopened.list_interactions(waiting_turn["id"], include_resolved=False)),
            }
        )

    for index, observed in enumerate(reopenings, start=1):
        assert observed == before, f"第 {index} 次重开改动了历史事实：{observed} != {before}"

    # 旧 unknown 不许被当成「再领一次」：它只能靠新证据开新 run，不能被重排成 queued。
    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    assert reopened.claim_attempt(unknown_turn["current_attempt_id"], worker_id="new-worker") is None, (
        "结果未知的回合被重新领取了：那正是「把可能已发生的写入做两遍」的路径"
    )
    assert _turn_statuses(reopened, turn_ids)[unknown_turn["id"]] == "outcome_unknown"


def test_a_future_checkpoint_schema_is_refused_by_name_not_guessed(tmp_path):
    """版本超出可理解范围时必须阻塞并说清楚，而不是当成空状态重置。"""

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="ask")
    turn = journal.create_turn(session["id"], request_id="future-checkpoint", prompt="继续")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None

    record = {
        "engine_id": ENGINE_ID,
        "schema_version": MAX_KNOWN_SCHEMA_VERSION,
        "outcome_status": "suspended",
        "payload": {
            "run_id": attempt["run_id"],
            "detail": "旧库停在这里",
            "side_effect_evidence": {},
            "messages": [],
            "tool_calls": [],
            "executed_tool_call_ids": [],
            "unexecuted_tool_call_ids": [],
            "pending_interactions": [],
            "config_fingerprint": "",
            "tools_fingerprint": "",
            "instructions_fingerprint": "",
            "policy_fingerprint": "",
        },
    }
    journal.save_checkpoint(
        record,
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        run_id=str(attempt["run_id"]),
    )
    assert load_checkpoint(journal, turn["id"]) is not None, "合法版本必须先读得回来"

    # 把已落库的 payload 版本改到未来：模拟“新版本写过、旧代码在读”的那一刻。
    with sqlite3.connect(story.agent_db_path) as connection:
        row = connection.execute(
            "SELECT schema_version, payload_json FROM agent_v2_checkpoints "
            "WHERE turn_id = ? AND project_id = ?",
            (turn["id"], "alpha"),
        ).fetchone()
        assert row is not None and int(row[0]) == MAX_KNOWN_SCHEMA_VERSION
        assert isinstance(json.loads(row[1]), dict)
        connection.execute(
            "UPDATE agent_v2_checkpoints SET schema_version = ? WHERE turn_id = ? AND project_id = ?",
            (MAX_KNOWN_SCHEMA_VERSION + 1, turn["id"], "alpha"),
        )

    with pytest.raises(AgentConflict) as raised:
        load_checkpoint(journal, turn["id"])
    assert str(MAX_KNOWN_SCHEMA_VERSION) in str(raised.value), (
        f"阻塞信息没有说明可理解到哪里：{raised.value}"
    )


def test_an_unknown_outcome_cannot_be_promoted_to_success():
    """终态表本身要拒绝把 unknown 改写成成功 —— 迁移与重开都绕过不去。"""

    unknown = HostOutcome(status="outcome_unknown", run_id="run-1", side_effect_evidence={"kind": "dispatch_window"})
    for status in ("completed", "failed", "canceled", "suspended"):
        with pytest.raises(ValueError):
            unknown.with_terminal(status)
