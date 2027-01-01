"""蓝图 HTTP：明确项目上下文、白名单请求体、错误码与更窄的预算 owner（B04）。"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend import story_blueprint_repository as repo
from backend.story_state import StoryStateStore


@pytest.fixture
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _project(client, project_id: str = "alpha") -> None:
    response = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": project_id.title()},
    )
    assert response.status_code == 200, response.text


def _chapter(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("章节正文原样。\n", encoding="utf-8")
    return store, store.create_chapter(note_path="章节/1.md", title="第一章")


def _current(client, scope_key: str, project_id: str = "alpha") -> dict:
    response = client.get(
        "/api/story/blueprints/current",
        params={"scope_key": scope_key, "project_id": project_id},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_pending_proposals_http_filters_project_scope_and_exact_target(client, tmp_path):
    _project(client)
    _project(client, "beta")
    store, chapter = _chapter(tmp_path)
    service = store.blueprint_service()
    drafts = []
    for key, content in (("book", {"structure": "全书手稿"}), (f"chapter:{chapter['id']}", {"direction": "章节原句"})):
        drafts.append(service.stage_proposal(
            target_snapshot=service.current(key)["target_ref"], content=content,
            source={"kind": "agent_tool_call", "id": key, "hash": "source"}, operation_id=f"stage-{key}",
        )["proposal"]["id"])
    def ids(**params):
        reply = client.get("/api/story/blueprints/proposals", params={"project_id": "alpha", **params})
        assert reply.status_code == 200, reply.text
        return [row["id"] for row in reply.json()["items"]]

    assert set(ids()) == set(drafts)
    assert ids(scope_key="book") == [drafts[0]]
    assert ids(scope_key="book", draft_id=drafts[1]) == []
    assert ids(draft_id=drafts[1]) == [drafts[1]]
    assert ids(project_id="beta", draft_id=drafts[0]) == []
    assert client.get("/api/story/blueprints/proposals?project_id=alpha&scope_key=bad").status_code == 400


def test_book_settings_switch_on_current_and_guide(client, monkeypatch):
    _project(client)
    for value, expected in (("0", True), ("1", False)):
        monkeypatch.setenv("STORYIDE_BOOK_SETTINGS_DISABLED", value)
        book = _current(client, "book")
        assert book["book_settings_available"] is expected
        assert "book_settings_available" not in book["content"]
        guide = client.get("/api/story/projects/alpha/creation-guide")
        assert guide.json()["book_settings_available"] is expected


def test_book_current_over_http_is_empty_and_writes_nothing(client, tmp_path):
    _project(client)

    first = _current(client, "book")
    second = _current(client, "book")

    assert first == second
    assert first["alignment"] == "empty"
    assert first["adopted_revision_id"] is None
    store = StoryStateStore(tmp_path, project_id="alpha")
    assert repo.scope_row_counts(store, "book") == {
        "story_blueprint_drafts": 0,
        "story_blueprint_revisions": 0,
        "story_blueprint_heads": 0,
    }


def test_save_then_adopt_over_http_keeps_the_manuscript_bytes(client, tmp_path):
    _project(client)
    store, chapter = _chapter(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    before = _current(client, scope_key)
    body = {
        "scope_key": scope_key,
        "content": {
            "kind": "chapter",
            "title": "第一章",
            "purpose": "看见灯塔",
            "goals": [{"id": "goal-1", "text": "灯塔必须出现"}],
            "direction": "由远及近",
        },
        "base_content_hash": before["content_hash"],
        "base_adopted_revision_id": before["adopted_revision_id"],
        "operation_id": "op_save_1",
    }

    saved = client.post("/api/story/blueprints/drafts", params={"project_id": "alpha"}, json=body)
    assert saved.status_code == 200, saved.text
    draft = saved.json()
    assert draft["revision"] == 1
    assert _current(client, scope_key)["content_hash"] == before["content_hash"]

    manuscript = (tmp_path / "章节" / "1.md").read_bytes()
    adopt_body = {
        "draft_id": draft["draft_id"],
        "expected_draft_revision": draft["revision"],
        "expected_current_hash": before["content_hash"],
        "expected_adopted_revision_id": before["adopted_revision_id"],
        "operation_id": "op_adopt_1",
    }
    adopted = client.post("/api/story/blueprints/adopt", params={"project_id": "alpha"}, json=adopt_body)
    assert adopted.status_code == 200, adopted.text
    receipt = adopted.json()

    after = store.get_chapter(chapter["id"])
    assert after["contract"]["goals"] == [{"id": "goal-1", "text": "灯塔必须出现"}]
    assert after["current_revision_id"] == chapter["current_revision_id"]
    assert after["status"] == chapter["status"]
    assert (tmp_path / "章节" / "1.md").read_bytes() == manuscript
    assert _current(client, scope_key)["adopted_revision_id"] == receipt["revision_id"]

    # 同一请求重放：原回执，第二个采用版本不会出现。
    replayed = client.post("/api/story/blueprints/adopt", params={"project_id": "alpha"}, json=adopt_body)
    assert replayed.status_code == 200
    assert replayed.json() == receipt


def test_unknown_request_fields_are_refused_instead_of_ignored(client, tmp_path):
    _project(client)
    _store, chapter = _chapter(tmp_path)

    response = client.post(
        "/api/story/blueprints/drafts",
        params={"project_id": "alpha"},
        json={
            "scope_key": f"chapter:{chapter['id']}",
            "content": {"kind": "chapter"},
            "operation_id": "op_1",
            # 客户端不能通过任何字段影响 provider / 工具 / 权限。
            "provider": "openai",
            "authorization_mode": "full",
        },
    )

    assert response.status_code == 422


def test_outline_endpoint_returns_chapter_purpose_and_beats(client, tmp_path):
    _project(client)
    _store, chapter = _chapter(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    before = _current(client, scope_key)
    body = {
        "scope_key": scope_key,
        "content": {
            "kind": "chapter",
            "title": "第一章",
            "purpose": "看见灯塔",
            "goals": [],
            "direction": "",
            "outline": [
                {"id": "beat-1", "text": "雾里先听见钟声"},
                {"id": "beat-2", "text": "灯火才亮"},
            ],
        },
        "base_content_hash": before["content_hash"],
        "base_adopted_revision_id": before["adopted_revision_id"],
        "operation_id": "op_outline_save",
    }
    saved = client.post("/api/story/blueprints/drafts", params={"project_id": "alpha"}, json=body)
    assert saved.status_code == 200, saved.text
    draft = saved.json()
    adopted = client.post(
        "/api/story/blueprints/adopt",
        params={"project_id": "alpha"},
        json={
            "draft_id": draft["draft_id"],
            "expected_draft_revision": draft["revision"],
            "expected_current_hash": before["content_hash"],
            "expected_adopted_revision_id": before["adopted_revision_id"],
            "operation_id": "op_outline_adopt",
        },
    )
    assert adopted.status_code == 200, adopted.text

    response = client.get("/api/story/blueprints/outline", params={"project_id": "alpha"})

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert items[0]["chapter_id"] == chapter["id"]
    assert items[0]["alignment"] == "adopted"
    assert items[0]["purpose"] == "看见灯塔"
    assert [beat["text"] for beat in items[0]["outline"]] == ["雾里先听见钟声", "灯火才亮"]


def test_proposal_from_source_endpoint_stages_an_outline_run_without_adopting(client, tmp_path):
    import json

    from backend.story_workflow_sources import workflow_result_hash

    _project(client)
    store, chapter = _chapter(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    before = _current(client, scope_key)
    result = {"outline": "第一拍\n第二拍"}
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '{}', ?, NULL, 'fp', 'ctx', ?, ?, ?)
            """,
            (
                "run_outline_1",
                store.project_id,
                chapter["id"],
                "outline",
                "key-run_outline_1",
                json.dumps(result, ensure_ascii=False),
                "succeeded",
                "2026-10-04T00:00:01Z",
                "2026-10-04T00:00:01Z",
            ),
        )

    response = client.post(
        "/api/story/blueprints/proposals/from-source",
        params={"project_id": "alpha"},
        json={
            "target_ref": before["target_ref"],
            "source_kind": "outline_result",
            "source_id": "run_outline_1",
            "source_hash": workflow_result_hash(result),
            "operation_id": "op_from_outline",
        },
    )

    assert response.status_code == 200, response.text
    proposal = response.json()["proposal"]
    assert proposal["status"] == "proposed"
    draft = store.blueprint_service().draft(proposal["id"])
    assert [beat["text"] for beat in draft["content"]["outline"]] == ["第一拍", "第二拍"]
    assert _current(client, scope_key)["content_hash"] == before["content_hash"]


def test_bad_scope_is_400_and_a_missing_chapter_is_404(client, tmp_path):
    _project(client)

    bad = client.get(
        "/api/story/blueprints/current",
        params={"scope_key": "chapters:1", "project_id": "alpha"},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "scope_invalid"

    missing = client.get(
        "/api/story/blueprints/current",
        params={"scope_key": "chapter:chapter_missing", "project_id": "alpha"},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "blueprint_not_found"


def test_another_project_cannot_read_this_projects_chapter_blueprint(client, tmp_path):
    _project(client, "alpha")
    _project(client, "beta")
    _store, chapter = _chapter(tmp_path, "alpha")

    response = client.get(
        "/api/story/blueprints/current",
        params={"scope_key": f"chapter:{chapter['id']}", "project_id": "beta"},
    )

    assert response.status_code == 404
    assert "第一章" not in response.text


def test_operations_endpoint_reports_absent_then_applied(client, tmp_path):
    _project(client)
    _store, chapter = _chapter(tmp_path)
    scope_key = f"chapter:{chapter['id']}"

    absent = client.get(
        "/api/story/blueprints/operations/op_missing", params={"project_id": "alpha"}
    )
    assert absent.status_code == 200
    assert absent.json()["status"] == "absent"

    current = _current(client, scope_key)
    saved = client.post(
        "/api/story/blueprints/drafts",
        params={"project_id": "alpha"},
        json={
            "scope_key": scope_key,
            "content": {"kind": "chapter", "goals": [{"id": "g1", "text": "目标"}]},
            "base_content_hash": current["content_hash"],
            "operation_id": "op_save_9",
        },
    )
    assert saved.status_code == 200, saved.text

    applied = client.get(
        "/api/story/blueprints/operations/op_save_9", params={"project_id": "alpha"}
    )
    assert applied.status_code == 200
    body = applied.json()
    assert body["status"] == "applied"
    assert body["kind"] == "save_draft"
    assert body["receipt"]["draft_id"] == saved.json()["draft_id"]


def test_stale_cursor_is_409_and_history_pages(client, tmp_path):
    _project(client)
    store, chapter = _chapter(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    current = _current(client, scope_key)

    for index in range(2):
        saved = client.post(
            "/api/story/blueprints/drafts",
            params={"project_id": "alpha"},
            json={
                "scope_key": scope_key,
                "content": {"kind": "chapter", "purpose": f"第{index}份"},
                "base_content_hash": current["content_hash"],
                "operation_id": f"op_save_{index}",
            },
        )
        assert saved.status_code == 200, saved.text

    first_page = client.get(
        "/api/story/blueprints/drafts",
        params={"scope_key": scope_key, "project_id": "alpha", "limit": 1},
    )
    assert first_page.status_code == 200
    assert first_page.json()["has_more"] is True
    cursor = first_page.json()["next_cursor"]
    assert cursor

    # 列表在游标之后变化：翻页必须显式 409。
    saved_more = client.post(
        "/api/story/blueprints/drafts",
        params={"project_id": "alpha"},
        json={
            "scope_key": scope_key,
            "content": {"kind": "chapter", "purpose": "又一份"},
            "base_content_hash": current["content_hash"],
            "operation_id": "op_save_after",
        },
    )
    assert saved_more.status_code == 200, saved_more.text
    stale = client.get(
        "/api/story/blueprints/drafts",
        params={"scope_key": scope_key, "project_id": "alpha", "limit": 1, "cursor": cursor},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "blueprint_cursor_stale"


def test_blueprint_router_owns_the_contract_routes_with_narrower_budgets():
    from backend.http.routers.blueprints import BlueprintDirectoryRoute, api_router
    from backend.http.story_json_budget import (
        BLUEPRINT_DIRECTORY_BYTES,
        BLUEPRINT_JSON_BYTES,
    )

    routes = {
        (route.path, tuple(sorted(route.methods or []))): route for route in api_router.routes
    }
    assert api_router.prefix == "/story/blueprints"
    for expected in (
        ("/story/blueprints/current", ("GET",)),
        ("/story/blueprints/chapters", ("GET",)),
        ("/story/blueprints/outline", ("GET",)),
        ("/story/blueprints/drafts", ("GET",)),
        ("/story/blueprints/drafts", ("POST",)),
        ("/story/blueprints/drafts/{draft_id}", ("GET",)),
        ("/story/blueprints/drafts/{draft_id}", ("PATCH",)),
        ("/story/blueprints/drafts/{draft_id}/reject", ("POST",)),
        ("/story/blueprints/adopt", ("POST",)),
        ("/story/blueprints/history", ("GET",)),
        ("/story/blueprints/history/{revision_id}", ("GET",)),
        ("/story/blueprints/restore", ("POST",)),
        ("/story/blueprints/proposals/from-source", ("POST",)),
        ("/story/blueprints/operations/{operation_id}", ("GET",)),
    ):
        assert expected in routes, expected

    directory = routes[("/story/blueprints/chapters", ("GET",))]
    assert isinstance(directory, BlueprintDirectoryRoute)
    assert directory.max_response_bytes == BLUEPRINT_DIRECTORY_BYTES == 64 * 1024
    detail = routes[("/story/blueprints/adopt", ("POST",))]
    assert detail.max_request_bytes == BLUEPRINT_JSON_BYTES == 320 * 1024
    assert detail.max_response_bytes == 320 * 1024

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/blueprints.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    # 路由层不反向依赖应用组装，也不在路由里写业务 SQL。
    assert all("backend.main" not in module for module in imports)
    assert "sqlite3" not in source_path.read_text(encoding="utf-8")


def test_character_voice_overview_endpoint_is_read_only_and_project_scoped(client, tmp_path):
    _project(client)
    _project(client, "beta")
    store = StoryStateStore(tmp_path, project_id="alpha")
    actor = store.create_entity(kind="character", name="小满")
    profile = {"speech_traits": "轻声", "catchphrases": ["你好"], "taboo_phrases": ["再见"],
               "dialogue_example": "给你留了饭。"}
    saved = client.patch(f"/api/story/entities/{actor['id']}/profile?project_id=alpha", json={
        "profile": {**profile, "background": "隐私"}, "expected_revision_id": actor["revision_id"],
    })
    assert saved.status_code == 200, saved.text
    path = "/api/story/blueprints/character-voices"
    page = client.get(path, params={"project_id": "alpha", "query": "小", "limit": 1})
    assert page.json() == {"project_id": "alpha", "total": 1, "items": [
        {"name": "小满", "entity_id": actor["id"], **profile}]}
    assert client.get(path, params={"project_id": "beta"}).json()["items"] == []
    assert client.get(path, params={"project_id": "alpha", "limit": 31}).status_code == 422
    assert client.post(path, params={"project_id": "alpha"}, json={}).status_code == 405
