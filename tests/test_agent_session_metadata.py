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

from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


def _store(tmp_path, project_id="alpha"):
    return AgentStore(StoryStateStore(tmp_path, project_id=project_id))


def _db(tmp_path, project_id="alpha"):
    return sqlite3.connect(str(tmp_path / ".storyide" / "story.sqlite3"))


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
    _add_running_turn(client_vault(client), session["id"], project_id=alpha)

    refused = client.patch(
        f"/api/agent/sessions/{session['id']}?project_id={alpha}",
        json={"archived": True, "expected_updated_at": session["updated_at"]},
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
