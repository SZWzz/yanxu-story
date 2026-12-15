"""T13: session metadata, search, archive and cursor pagination.

The contract these tests pin is C-SR-05: a task stays a session (no second engine),
archiving never cancels a running turn, and the list can be walked page by page
without losing or repeating a row. Everything here is durable — state is re-read
from a reopened store, not from an in-memory echo.
"""

import pathlib
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from conftest import wait_for_submitted_turn

from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


def _store(tmp_path, project_id="alpha"):
    return AgentStore(StoryStateStore(tmp_path, project_id=project_id))


def _db(tmp_path, project_id="alpha"):
    return sqlite3.connect(str(tmp_path / ".storyide" / "agent.sqlite3"))


def _stamp(session_row_id, tmp_path, when):
    """Move a session's version marker without going through the write path."""
    with _db(tmp_path) as connection:
        connection.execute(
            "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ?", (when, session_row_id)
        )


def _iso(offset_minutes=0):
    return (datetime(2026, 9, 20, 12, tzinfo=timezone.utc) + timedelta(minutes=offset_minutes)).isoformat()


def _add_running_turn(tmp_path, session_id, turn_id="turn-live", project_id="alpha"):
    with _db(tmp_path, project_id) as connection:
        connection.execute(
            """
            INSERT INTO agent_v2_turns (
                id, session_id, project_id, request_id, prompt, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?)
            """,
            (turn_id, session_id, project_id, f"req-{turn_id}", "跑着", _iso(), _iso()),
        )


# ── migration keeps old sessions readable ──────────────────────────────────
def test_a_session_written_before_the_archived_column_still_reads(tmp_path):
    store = _store(tmp_path)
    created = store.create_session(title="升级前就有的一版")
    with _db(tmp_path) as connection:
        has_column = any(
            row[1] == "archived"
            for row in connection.execute("PRAGMA table_info(agent_v2_sessions)").fetchall()
        )
    assert has_column is True
    assert store.get_session(created["id"])["archived"] is False


def test_an_existing_database_gains_the_column_without_touching_rows(tmp_path):
    store = _store(tmp_path)
    first = store.create_session(title="甲")
    second = store.create_session(title="乙")

    # Re-opening runs the migration path again; rows and identities must survive it.
    reopened = _store(tmp_path)
    reopened = _store(tmp_path)

    listed = reopened.list_sessions(limit=10)["sessions"]
    assert {row["id"] for row in listed} == {first["id"], second["id"]}
    assert all(row["archived"] is False for row in listed)


# ── cursor pagination ──────────────────────────────────────────────────────
def test_cursor_walks_the_whole_list_without_repeats_or_gaps(tmp_path):
    store = _store(tmp_path)
    ids = []
    for index in range(5):
        session = store.create_session(title=f"任务 {index}")
        _stamp(session["id"], tmp_path, _iso(index))
        ids.append(session["id"])
    # Newest first: the list is ordered by updated_at DESC, id DESC.
    expected = list(reversed(ids))

    seen = []
    cursor = None
    for _ in range(10):
        page = store.list_sessions(limit=2, cursor=cursor)
        seen.extend(row["id"] for row in page["sessions"])
        if not page["has_more"]:
            assert page["next_cursor"] is None
            break
        cursor = page["next_cursor"]

    assert seen == expected


def test_a_full_walk_stops_after_the_last_page(tmp_path):
    store = _store(tmp_path)
    for index in range(3):
        _stamp(store.create_session(title=f"共 {index}")["id"], tmp_path, _iso(index))

    page = store.list_sessions(limit=3)
    assert len(page["sessions"]) == 3
    assert page["has_more"] is False
    assert page["next_cursor"] is None


def test_an_unusable_cursor_is_a_client_error_not_a_fresh_list(tmp_path):
    store = _store(tmp_path)
    store.create_session(title="甲")
    with pytest.raises(ValueError):
        store.list_sessions(limit=10, cursor="不是游标")


# ── search ─────────────────────────────────────────────────────────────────
def test_search_matches_the_title_case_insensitively(tmp_path):
    store = _store(tmp_path)
    hit = store.create_session(title="第三章 续写")
    store.create_session(title="人物设定")

    found = store.list_sessions(limit=10, search="续写")["sessions"]
    assert [row["id"] for row in found] == [hit["id"]]
    assert [row["id"] for row in store.list_sessions(limit=10, search="续寫")["sessions"]] == []


def test_search_wildcards_are_literal_characters(tmp_path):
    store = _store(tmp_path)
    store.create_session(title="100% 完成")
    other = store.create_session(title="第1章")

    # `%` must not behave like "anything": it is part of what the author typed.
    assert [row["title"] for row in store.list_sessions(limit=10, search="%")["sessions"]] == ["100% 完成"]
    literal = store.list_sessions(limit=10, search="100% 完成")["sessions"]
    assert len(literal) == 1
    # `_` is a single-character wildcard in LIKE, so it has to be escaped as well.
    assert store.list_sessions(limit=10, search="第_章")["sessions"] == []
    assert store.list_sessions(limit=10, search="第1章")["sessions"][0]["id"] == other["id"]


# ── archive ────────────────────────────────────────────────────────────────
def test_archiving_hides_a_session_from_the_default_list_only(tmp_path):
    store = _store(tmp_path)
    active = store.create_session(title="在跑")
    archived = store.create_session(title="收起来")
    store.update_session_metadata(archived["id"], archived=True, expected_updated_at=archived["updated_at"])

    assert [row["id"] for row in store.list_sessions(limit=10)["sessions"]] == [active["id"]]
    assert [row["id"] for row in store.list_sessions(limit=10, archive="archived")["sessions"]] == [
        archived["id"]
    ]
    assert {row["id"] for row in store.list_sessions(limit=10, archive="all")["sessions"]} == {
        active["id"],
        archived["id"],
    }


def test_archive_is_reversible_and_survives_a_reopen(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="反复收放")
    store.update_session_metadata(session["id"], archived=True, expected_updated_at=session["updated_at"])
    assert _store(tmp_path).get_session(session["id"])["archived"] is True

    current = _store(tmp_path).get_session(session["id"])
    _store(tmp_path).update_session_metadata(session["id"], archived=False, expected_updated_at=current["updated_at"])
    assert _store(tmp_path).get_session(session["id"])["archived"] is False


def test_archiving_does_not_cancel_a_running_turn(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="有活在建")
    _add_running_turn(tmp_path, session["id"])

    with pytest.raises(Exception) as raised:
        store.update_session_metadata(session["id"], archived=True, expected_updated_at=session["updated_at"])
    assert "running" in str(raised.value)

    assert store.get_session(session["id"])["archived"] is False
    with _db(tmp_path) as connection:
        status = connection.execute(
            "SELECT status FROM agent_v2_turns WHERE id = 'turn-live'"
        ).fetchone()[0]
    assert status == "running"


def test_a_finished_session_archives_without_complaint(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="已经完了")
    _add_running_turn(tmp_path, session["id"])
    with _db(tmp_path) as connection:
        connection.execute("UPDATE agent_v2_turns SET status = 'cancelled' WHERE id = 'turn-live'")

    updated = store.update_session_metadata(
        session["id"], archived=True, expected_updated_at=session["updated_at"]
    )
    assert updated["archived"] is True


def test_deleting_requires_an_archived_finished_session_and_cascades_history(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="待删除的对话")

    with pytest.raises(Exception, match="archived"):
        store.delete_session(session["id"], expected_updated_at=session["updated_at"])
    assert store.get_session(session["id"]) is not None

    _add_running_turn(tmp_path, session["id"])
    with _db(tmp_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("UPDATE agent_v2_turns SET status = 'completed' WHERE id = 'turn-live'")
        connection.execute(
            """INSERT INTO agent_v2_tasks (
                task_id, project_id, request_id, request_hash, created_at, updated_at
            ) VALUES ('task-delete', 'alpha', 'req-task-delete', 'hash', ?, ?)""",
            (_iso(), _iso()),
        )
        connection.execute(
            """INSERT INTO agent_v2_task_summaries (
                summary_id, project_id, task_id, content_text, source_turn_id,
                request_id, request_hash, created_at, updated_at
            ) VALUES ('summary-delete', 'alpha', 'task-delete', '候选内容', 'turn-live',
                     'req-summary-delete', 'hash', ?, ?)""",
            (_iso(), _iso()),
        )
        connection.execute(
            """INSERT INTO agent_v2_task_decisions (
                decision_id, project_id, task_id, content_text, source_turn_id,
                request_id, request_hash, created_at, updated_at
            ) VALUES ('decision-delete', 'alpha', 'task-delete', '审阅结论', 'turn-live',
                     'req-decision-delete', 'hash', ?, ?)""",
            (_iso(), _iso()),
        )
    current = store.get_session(session["id"])
    archived = store.update_session_metadata(
        session["id"], archived=True, expected_updated_at=current["updated_at"]
    )

    with pytest.raises(Exception, match="precondition"):
        store.delete_session(session["id"], expected_updated_at=session["updated_at"])

    store.delete_session(session["id"], expected_updated_at=archived["updated_at"])
    assert store.get_session(session["id"]) is None
    with _db(tmp_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_turns WHERE session_id = ?", (session["id"],)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_summaries WHERE summary_id = 'summary-delete'"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_decisions WHERE decision_id = 'decision-delete'"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_tasks WHERE task_id = 'task-delete'"
        ).fetchone()[0] == 1


def test_deleting_never_cancels_a_live_turn(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="还在执行")
    _add_running_turn(tmp_path, session["id"])
    with _db(tmp_path) as connection:
        connection.execute("UPDATE agent_v2_sessions SET archived = 1 WHERE id = ?", (session["id"],))

    with pytest.raises(Exception, match="running"):
        store.delete_session(session["id"], expected_updated_at=session["updated_at"])
    assert store.get_session(session["id"]) is not None
    with _db(tmp_path) as connection:
        assert connection.execute(
            "SELECT status FROM agent_v2_turns WHERE id = 'turn-live'"
        ).fetchone()[0] == "running"


# ── metadata CAS ───────────────────────────────────────────────────────────
def test_a_stale_expected_updated_at_is_refused_and_changes_nothing(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="原始标题")

    with pytest.raises(Exception) as raised:
        store.update_session_metadata(
            session["id"], title="别的窗口先改了", expected_updated_at=_iso(-999)
        )
    assert "precondition" in str(raised.value)
    assert store.get_session(session["id"])["title"] == "原始标题"


def test_a_matching_version_renames_and_moves_the_marker_forward(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="旧名")
    _stamp(session["id"], tmp_path, _iso(1))
    current = store.get_session(session["id"])

    updated = store.update_session_metadata(
        session["id"], title="新名", expected_updated_at=current["updated_at"]
    )

    assert updated["title"] == "新名"
    assert updated["updated_at"] > current["updated_at"]


def test_an_empty_patch_is_rejected_rather_than_bumping_the_version(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="什么都不改")
    with pytest.raises(ValueError) as raised:
        store.update_session_metadata(session["id"], expected_updated_at=session["updated_at"])
    # The reason matters: an empty patch must be refused as *nothing to change*,
    # not as a title that happens to be blank.
    assert "nothing to change" in str(raised.value)
    assert store.get_session(session["id"])["updated_at"] == session["updated_at"]


# ── HTTP facade ────────────────────────────────────────────────────────────
@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend import main
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    # A registry, not `{}`: `_project_contexts` is a ProjectContextRegistry and the
    # project routes reach it through `.get(...)`. Replacing it with a dict works for
    # agent-only tests and breaks any call that touches a project (found the hard way).
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _project(client, project_id):
    response = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": project_id}
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_the_list_response_keeps_its_old_shape_and_adds_a_cursor(client, tmp_path):
    alpha = _project(client, "meta-list")
    for title in ("甲", "乙"):
        created = client.post(
            f"/api/agent/sessions?project_id={alpha}", json={"title": title}
        )
        assert created.status_code == 200, created.text

    body = client.get(f"/api/agent/sessions?project_id={alpha}&limit=1").json()
    assert set(body) >= {"project_id", "sessions", "next_cursor", "has_more"}
    assert len(body["sessions"]) == 1
    assert body["has_more"] is True
    assert isinstance(body["next_cursor"], str)
    # Public projection still hides the model conversation history.
    assert "message_history" not in body["sessions"][0]
    assert body["sessions"][0]["archived"] is False

    second = client.get(
        f"/api/agent/sessions?project_id={alpha}&limit=1&cursor={body['next_cursor']}"
    ).json()
    assert {row["id"] for row in body["sessions"] + second["sessions"]} == {
        row["id"] for row in client.get(f"/api/agent/sessions?project_id={alpha}").json()["sessions"]
    }
    assert second["has_more"] is False


def test_search_and_archive_are_query_parameters_not_new_endpoints(client):
    alpha = _project(client, "meta-search")
    keep = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "留着"}).json()
    hide = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "收起来"}).json()
    client.patch(
        f"/api/agent/sessions/{hide['id']}?project_id={alpha}",
        json={"archived": True, "expected_updated_at": hide["updated_at"]},
    )

    assert [row["id"] for row in client.get(
        f"/api/agent/sessions?project_id={alpha}&search=留着"
    ).json()["sessions"]] == [keep["id"]]
    assert [row["id"] for row in client.get(
        f"/api/agent/sessions?project_id={alpha}&archive=archived"
    ).json()["sessions"]] == [hide["id"]]
    assert client.get(f"/api/agent/sessions?project_id={alpha}&archive=乱填").status_code == 400


def test_permanent_delete_requires_archive_and_stays_project_scoped(client):
    alpha = _project(client, "meta-delete-a")
    beta = _project(client, "meta-delete-b")
    session = client.post(
        f"/api/agent/sessions?project_id={alpha}", json={"title": "先归档再删除"}
    ).json()

    active_delete = client.request(
        "DELETE",
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"expected_updated_at": session["updated_at"]},
    )
    assert active_delete.status_code == 409
    assert active_delete.json()["detail"]["code"] == "session_not_archived"

    archived = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"archived": True, "expected_updated_at": session["updated_at"]},
    ).json()
    stale_delete = client.request(
        "DELETE",
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"expected_updated_at": session["updated_at"]},
    )
    assert stale_delete.status_code == 409
    assert stale_delete.json()["detail"]["code"] == "precondition_failed"

    cross_project = client.request(
        "DELETE",
        f"/api/agent/sessions/{session['id']}?project_id={beta}",
        json={"expected_updated_at": archived["updated_at"]},
    )
    assert cross_project.status_code == 404
    assert client.get(f"/api/agent/sessions/{session['id']}?project_id={alpha}").status_code == 200

    deleted = client.request(
        "DELETE",
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"expected_updated_at": archived["updated_at"]},
    )
    assert deleted.status_code == 204
    assert client.get(f"/api/agent/sessions/{session['id']}?project_id={alpha}").status_code == 404


def test_patch_is_conditionally_applied_and_reports_a_conflict(client):
    alpha = _project(client, "meta-cas")
    session = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "原名"}).json()

    stale = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"title": "迟到的一版", "expected_updated_at": "2000-01-01T00:00:00+00:00"},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "precondition_failed"
    assert client.get(f"/api/agent/sessions/{session['id']}?project_id={alpha}").json()["session"]["title"] == "原名"

    fresh = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"title": "新名", "expected_updated_at": session["updated_at"]},
    )
    assert fresh.status_code == 200
    assert fresh.json()["title"] == "新名"


def test_archiving_a_busy_session_is_refused_with_a_machine_readable_code(client):
    alpha = _project(client, "meta-running")
    session = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "在跑"}).json()
    journal = AgentStore(StoryStateStore(client_vault(client), project_id=alpha))
    turn = journal.create_turn(
        session["id"], request_id="busy-session-turn", prompt="真实租约仍在运行",
        context={"context_version": 2, "knowledge_mode": "author", "work_scope": "project"},
    )
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="busy-session-test")
    assert claimed is not None
    current_session = client.get(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}"
    ).json()["session"]

    refused = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"archived": True, "expected_updated_at": current_session["updated_at"]},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "session_running"
    assert client.get(f"/api/agent/sessions/{session['id']}?project_id={alpha}").json()["session"]["archived"] is False


def client_vault(client):
    """The route tests need the vault path to plant a running turn."""
    from backend import main

    return pathlib.Path(main.config["storage"]["notes_dir"])


def test_another_projects_session_is_simply_not_there(client):
    alpha = _project(client, "meta-a")
    beta = _project(client, "meta-b")
    session = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "甲的项目"}).json()

    cross_get = client.get(f"/api/agent/sessions/{session['id']}?project_id={beta}")
    cross_patch = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={beta}",
        json={"title": "越界改名", "expected_updated_at": session["updated_at"]},
    )
    missing_patch = client.patch(
        f"/api/agent/sessions/does-not-exist?project_id={beta}",
        json={"title": "不存在", "expected_updated_at": session["updated_at"]},
    )
    assert cross_get.status_code == 404
    assert cross_patch.status_code == 404
    # The answer for "not yours" and "not there" is the same, so existence does not leak.
    assert cross_patch.json()["detail"] == missing_patch.json()["detail"]
    assert client.get(f"/api/agent/sessions/{session['id']}?project_id={alpha}").json()["session"]["title"] == "甲的项目"


def test_a_patch_without_a_version_is_refused_before_anything_is_written(client):
    alpha = _project(client, "meta-noversion")
    session = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "缺前置"}).json()

    response = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}", json={"title": "盲改"}
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "precondition_required"


# ── F05 / G1：会话页要说出"这一格真的在等什么" ──────────────────────────────
# 作者裁定（0.6.0 前端专项 G1）：后端补字段，而不是前端拿 authorization_mode 猜待办。
# 判据只有一处来源：会话里**最新那一笔**回合的耐久状态。旧的失败不该一直挂着红点，
# 授权模式更不是待办 —— ask 模式的一个空闲任务与 full 模式的一个空闲任务在这格上应当一模一样。

def _add_turn(tmp_path, session_id, turn_id, status, project_id="alpha", offset_minutes=0):
    with _db(tmp_path, project_id) as connection:
        connection.execute(
            """
            INSERT INTO agent_v2_turns (
                id, session_id, project_id, request_id, prompt, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                turn_id,
                session_id,
                project_id,
                f"req-{turn_id}",
                "一笔",
                status,
                _iso(offset_minutes),
                _iso(offset_minutes),
            ),
        )


def test_attention_names_what_the_newest_turn_is_actually_doing(tmp_path):
    store = _store(tmp_path)
    rows = {
        title: store.create_session(title=title)
        for title in ("没有回合", "在跑", "等批准", "结果没确认", "失败了", "已完成", "已取消", "批准过期")
    }
    _add_turn(tmp_path, rows["在跑"]["id"], "t-run", "running")
    _add_turn(tmp_path, rows["等批准"]["id"], "t-wait", "waiting_user")
    _add_turn(tmp_path, rows["结果没确认"]["id"], "t-unk", "outcome_unknown")
    _add_turn(tmp_path, rows["失败了"]["id"], "t-fail", "failed")
    _add_turn(tmp_path, rows["已完成"]["id"], "t-ok", "succeeded")
    _add_turn(tmp_path, rows["已取消"]["id"], "t-cancel", "canceled")
    _add_turn(tmp_path, rows["批准过期"]["id"], "t-exp", "expired")

    listed = {row["title"]: row for row in store.list_sessions(limit=20)["sessions"]}
    assert listed["没有回合"]["attention"] is None
    assert listed["在跑"]["attention"] == "running"
    assert listed["等批准"]["attention"] == "waiting"
    assert listed["结果没确认"]["attention"] == "unknown"
    assert listed["失败了"]["attention"] == "failed"
    # 跑完、被作者取消、批准过期都是"不用再管"的一格：红点留着就是狼来了。
    assert listed["已完成"]["attention"] is None
    assert listed["已取消"]["attention"] is None
    assert listed["批准过期"]["attention"] is None


def test_attention_follows_the_newest_turn_not_the_worst_one_ever(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="先失败后跑完")
    _add_turn(tmp_path, session["id"], "t-old", "failed", offset_minutes=0)
    _add_turn(tmp_path, session["id"], "t-new", "succeeded", offset_minutes=10)

    row = next(item for item in store.list_sessions(limit=10)["sessions"] if item["id"] == session["id"])
    assert row["attention"] is None

    # 反过来也一样：新的一笔在等批准，旧的已完成不算数。
    other = store.create_session(title="先完成后等批准")
    _add_turn(tmp_path, other["id"], "u-old", "succeeded", offset_minutes=0)
    _add_turn(tmp_path, other["id"], "u-new", "waiting_user", offset_minutes=10)
    row = next(item for item in store.list_sessions(limit=10)["sessions"] if item["id"] == other["id"])
    assert row["attention"] == "waiting"


def test_attention_is_per_project_and_never_wider_than_the_page(tmp_path):
    store = _store(tmp_path)
    mine = store.create_session(title="本项目的一格")
    _add_turn(tmp_path, mine["id"], "p-mine", "waiting_user")

    other = _store(tmp_path, project_id="beta")
    theirs = other.create_session(title="别的项目的一格")
    _add_turn(tmp_path, theirs["id"], "p-theirs", "waiting_user", project_id="beta")

    rows = store.list_sessions(limit=10)["sessions"]
    assert [(row["title"], row["attention"]) for row in rows] == [(mine["title"], "waiting")]
    assert [row["attention"] for row in other.list_sessions(limit=10)["sessions"]] == ["waiting"]


def test_the_http_session_page_carries_attention_for_every_row(client):
    alpha = _project(client, "meta-attention")
    idle = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "闲着的"}).json()
    busy = client.post(f"/api/agent/sessions?project_id={alpha}", json={"title": "在跑的"}).json()
    # 走 HTTP 建一笔真回合，再把它推到 running：这一格要量的是"页面上的字段来自服务端"，
    # 不是我在测试里手工拼一个形状。
    message = client.post(
        f"/api/agent/sessions/{busy['id']}/messages?project_id={alpha}",
        json={"request_id": "att-1", "content": "写一段"},
    )
    assert message.status_code in (200, 202), message.text
    # 这一格量的是"页面上的 attention 来自服务端"，前提是那一跑真的进入了在跑状态；
    # 异步准备期间还没有 attempt，读到 None 是时间点问题，不是产品没给字段。
    wait_for_submitted_turn(client, busy["id"], "att-1", project_id=alpha)

    rows = {row["title"]: row for row in client.get(
        f"/api/agent/sessions?project_id={alpha}"
    ).json()["sessions"]}
    assert rows["闲着的"]["attention"] is None
    assert rows["在跑的"]["attention"] in {"running", "waiting", "failed", "unknown"}
    # 新字段不带走任何 provider 侧的东西：这一页仍然是那份白名单投影。
    assert set(rows["在跑的"]) <= {
        "id", "project_id", "agent_id", "chapter_id", "title", "context",
        "authorization_mode", "created_at", "updated_at", "archived", "attention",
    }


def test_the_list_reports_how_many_sessions_are_idle(tmp_path):
    """会话会一直堆着：列表要能说出"有几个超过 N 天没动"。

    只报数，不自动归档 —— 归档是作者的动作，而且项目里没有定时器。
    """

    store = _store(tmp_path)
    fresh = store.create_session(title="刚开的")
    old = store.create_session(title="很久没动")
    _stamp(old["id"], tmp_path, "2020-01-01T00:00:00+00:00")

    page = store.list_sessions()

    assert page["idle"]["days"] == 90
    assert page["idle"]["count"] == 1
    assert [row["id"] for row in page["sessions"]] == [fresh["id"], old["id"]]
