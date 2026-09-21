"""审批过期（§10.1「另跑…审批过期」）：一条被放过的批准不会变成写入。

盘点时实测 `grep -rn interaction_expired tests/` = **0 命中** —— 过期这条状态在 0.4.0 之前
没有任何一层测过它，而它是零容忍清单里"未授权正典修改"的近邻：作者没答，Agent 就不能写。

这里用产品自己的 API 把时间推到过期（`persist_deferred_interaction(expires_in_seconds=…)`
本来就接受这个参数），不去改数据库行、也不伪造服务端答复。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.agent_store import AgentExpired, AgentStore  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402

# `AgentStore._lease_expiry` 把 TTL 夹在 `max(1.0, seconds)`，所以"已过期"只能靠
# 取最短的 1 秒再让时间真的走过去 —— 不去改数据库行，也不伪造服务端答复。
DEADLINE_SECONDS = 1.05


def _wait_past_deadline() -> None:
    time.sleep(DEADLINE_SECONDS)


PENDING = {
    "kind": "approval",
    "items": [
        {"tool_call_id": "call-write", "tool_name": "write_chapter", "args": {"path": "章节/第一章.md"}, "preview": {}}
    ],
}


def _waiting_store(tmp_path, *, expires_in_seconds: float):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id=f"expire-{expires_in_seconds}", prompt="改章节")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending=dict(PENDING),
        result_history=[],
        expires_in_seconds=expires_in_seconds,
    )
    return store, session["id"], turn, waiting


def test_a_due_interaction_is_closed_as_expired_without_resuming_the_write(tmp_path):
    store, session_id, turn, waiting = _waiting_store(tmp_path, expires_in_seconds=DEADLINE_SECONDS)
    assert waiting["pending_interaction"]["expires_at"]
    assert store.get_turn(turn["id"])["status"] == "waiting_user"

    _wait_past_deadline()
    closed = store.expire_due_interactions()

    assert [row["turn"]["id"] for row in closed] == [turn["id"]]
    assert [row["event"]["type"] for row in closed] == ["run_expired"]
    expired = store.get_turn(turn["id"])
    assert expired["status"] == "expired"
    assert expired["error_code"] == "interaction_expired"
    assert expired["pending_interaction"] in (None, {}), "过期之后界面还会亮着批准按钮"
    # 关键的一条：过期不产生续跑 attempt，也就没有人替作者把那一笔写下去。
    assert [attempt["trigger"] for attempt in store.list_attempts(turn["id"])] == ["submit"]
    events = store.list_events(session_id, after=0, limit=100, public=True)
    types = [event["type"] for event in events if event["turn_id"] == turn["id"]]
    assert types[-1] == "run_expired", types
    assert types.count("run_expired") == 1, types
    assert events[-1]["payload"]["code"] == "interaction_expired"


def test_approving_after_the_deadline_is_refused_and_stays_refused(tmp_path):
    store, _session_id, turn, waiting = _waiting_store(tmp_path, expires_in_seconds=DEADLINE_SECONDS)
    item = waiting["pending_interaction"]["items"][0]

    _wait_past_deadline()
    with pytest.raises(AgentExpired):
        store.resolve_interaction(
            turn_id=turn["id"],
            interaction_id=item["interaction_id"],
            version=item["version"],
            decision={"approved": True},
        )

    # 被拒的那一次不许把事实留在"还在等"的形状里：再读一次仍是 expired，再批准仍被拒。
    assert store.get_turn(turn["id"])["status"] == "expired"
    with pytest.raises(AgentExpired):
        store.resolve_interaction(
            turn_id=turn["id"],
            interaction_id=item["interaction_id"],
            version=item["version"],
            decision={"approved": True},
        )
    assert [attempt["trigger"] for attempt in store.list_attempts(turn["id"])] == ["submit"]


def test_the_sweep_only_closes_due_rows_and_is_idempotent(tmp_path):
    # 两个项目共用一个 vault 库（`ProjectContext` 只分区 notes），所以"只清本项目、
    # 且到期判定真的看过时间"必须一起测：不隔离会越界改别人的回合，不判时间会把
    # 还在等作者的那一条一起关掉。
    due = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    later = AgentStore(StoryStateStore(tmp_path, project_id="beta"))
    due_session = due.create_session()
    due_turn = due.create_turn(due_session["id"], request_id="due", prompt="改章节")
    due.claim_attempt(due_turn["current_attempt_id"], worker_id="worker")
    due.persist_deferred_interaction(
        turn_id=due_turn["id"],
        attempt_id=due_turn["current_attempt_id"],
        pending=dict(PENDING),
        result_history=[],
        expires_in_seconds=DEADLINE_SECONDS,
    )
    later_session = later.create_session()
    later_turn = later.create_turn(later_session["id"], request_id="later", prompt="改章节")
    later.claim_attempt(later_turn["current_attempt_id"], worker_id="worker")
    later.persist_deferred_interaction(
        turn_id=later_turn["id"],
        attempt_id=later_turn["current_attempt_id"],
        pending=dict(PENDING),
        result_history=[],
        expires_in_seconds=3600.0,
    )

    _wait_past_deadline()
    assert [row["turn"]["id"] for row in due.expire_due_interactions()] == [due_turn["id"]]
    assert due.expire_due_interactions() == [], "同一批过期清了两次，第二次不该还有东西"
    assert later.get_turn(later_turn["id"])["status"] == "waiting_user", "未到期的那一条被别人的清扫关掉了"


def test_a_restarted_service_reports_the_expired_turn_from_durable_rows(tmp_path):
    store, session_id, turn, _waiting = _waiting_store(tmp_path, expires_in_seconds=DEADLINE_SECONDS)
    _wait_past_deadline()
    store.expire_due_interactions()

    # 另开一条连接 = 重启：过期是落库的事实，不是进程里的计时器。
    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    timeline = reopened.get_timeline(session_id, after=0, limit=50)
    row = timeline["turns"][0]
    assert row["status"] == "expired"
    assert row["error_code"] == "interaction_expired"
    assert row["pending_interaction"] in (None, {})
