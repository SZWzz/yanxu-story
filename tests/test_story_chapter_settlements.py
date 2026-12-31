"""Phase 2 TDD tests: chapter settlement writeback, freshness, precedence, hooks, HTTP, and tools."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_blueprint_rules import BlueprintValidationError
from backend.story_continuity_hints import format_continuity_prompt, resolve_predecessor_handoff
from backend.story_model_call import ModelCallError
from backend.story_state import StoryStateError, StoryStateStore
from backend.story_documents import ChapterDocumentAdapter


def _make_store_with_chapters(tmp_path: Path, project_id: str = "alpha", count: int = 3):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    chapters_dir = tmp_path / "章节"
    chapters_dir.mkdir(exist_ok=True)
    chapters = []
    for idx in range(1, count + 1):
        note_path = f"章节/{idx:02d}.md"
        body = f"# 第{idx}章\n\n林夜在渡口茶棚发现了带血的账册，并听见船底三声叩击。\n"
        (tmp_path / note_path).write_text(body, encoding="utf-8")
        chapters.append(store.create_chapter(note_path=note_path, title=f"第{idx}章"))
    return store, chapters


def _invoke_tool(name: str, context: AgentToolContext, args: dict):
    registry = build_story_tool_registry()
    tool = registry.get(name)
    assert tool is not None, f"tool {name} not registered"
    result = tool.handler(context, tool.args_model(**args))
    return asyncio.run(result) if asyncio.iscoroutine(result) else result


def _adopt_chapter_blueprint(service, chapter_id: str, content: dict, op_prefix: str):
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content=content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id=f"{op_prefix}:save",
    )
    return service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=saved["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id=f"{op_prefix}:adopt",
    )


def _setup_client(monkeypatch, tmp_path: Path, project_id: str = "settle-proj") -> tuple[TestClient, Path]:
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": project_id, "name": "结算测试"})
    assert res.status_code in (200, 201), res.text
    return client, vault


def test_schema_and_project_isolation(tmp_path: Path):
    from backend.story_continuity_schema import CONTINUITY_TABLES
    from backend.story_continuity_service import ChapterSettlementService

    assert CONTINUITY_TABLES == ("story_chapter_settlements",)
    alpha, alpha_chs = _make_store_with_chapters(tmp_path, project_id="alpha", count=1)
    beta, beta_chs = _make_store_with_chapters(tmp_path, project_id="beta", count=1)

    with alpha._connect() as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "story_chapter_settlements" in tables

    svc_a = ChapterSettlementService(alpha, notes_root=tmp_path)
    svc_b = ChapterSettlementService(beta, notes_root=tmp_path)
    row_a = svc_a.save_author_settlement(
        alpha_chs[0]["id"],
        {"actual_exit_state": {"location": "渡口茶棚", "hook": "三声叩击"}},
    )
    assert row_a["project_id"] == "alpha"
    assert row_a["origin"] == "author"
    assert row_a["status"] == "author_edited"
    assert row_a["freshness"]["state"] == "fresh"

    # Project beta must NOT see alpha's settlement
    assert svc_b.list_settlements(alpha_chs[0]["id"]) == []
    assert svc_b.get_latest_settlement(alpha_chs[0]["id"]) is None
    assert svc_b.get_effective_settlement(alpha_chs[0]["id"]) is None
    assert svc_b.list_settlements(beta_chs[0]["id"]) == []


def test_normalize_settlement_payload_validation():
    from backend.story_continuity_repository import normalize_settlement_payload

    normalized = normalize_settlement_payload({
        "actual_exit_state": {
            "time_anchor": "  三更雨夜  ",
            "location": " 城南码头 ",
            "pov_knowledge": [" 账册失踪 ", "  "],
            "open_threads": ["黑衣人"],
            "emotional_state": " 戒备 ",
            "hook": " 船底叩击 ",
        },
        "deviations": [" 地点提前转至码头 ", ""],
        "new_facts": [" 账册上有朱砂印 "],
        "resolved_threads": [" 渡口暗号 "],
    })
    assert normalized["actual_exit_state"] == {
        "time_anchor": "三更雨夜",
        "location": "城南码头",
        "pov_knowledge": ["账册失踪"],
        "open_threads": ["黑衣人"],
        "emotional_state": "戒备",
        "hook": "船底叩击",
    }
    assert normalized["deviations"] == ["地点提前转至码头"]
    assert normalized["new_facts"] == ["账册上有朱砂印"]
    assert normalized["resolved_threads"] == ["渡口暗号"]

    with pytest.raises(BlueprintValidationError):
        normalize_settlement_payload("not-a-dict")  # type: ignore[arg-type]

    with pytest.raises(BlueprintValidationError):
        normalize_settlement_payload({"deviations": [f"d{i}" for i in range(17)]})

    with pytest.raises(BlueprintValidationError):
        normalize_settlement_payload({"new_facts": [f"f{i}" for i in range(25)]})

    with pytest.raises(BlueprintValidationError):
        normalize_settlement_payload({"resolved_threads": ["x" * 401]})

    with pytest.raises(BlueprintValidationError):
        normalize_settlement_payload({"actual_exit_state": {"location": "地" * 501}})


def test_story_commit_snapshot_and_restore_settlements_and_skips_deleted_chapters(tmp_path: Path):
    from backend.story_continuity_service import ChapterSettlementService

    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    ch1, ch2 = chapters
    svc = ChapterSettlementService(store, notes_root=tmp_path)

    s1 = svc.save_author_settlement(
        ch1["id"],
        {"actual_exit_state": {"location": "茶棚"}, "new_facts": ["线索A"]},
    )
    commit1 = store.create_commit(message="with ch1 settlement")
    commit1_full = store.get_commit(commit1["id"])
    assert len(commit1_full["snapshot"]["settlements"]) == 1
    assert commit1_full["snapshot"]["settlements"][0]["id"] == s1["id"]

    # Add a second settlement and also a row pointing to a nonexistent chapter in the snapshot
    svc.save_author_settlement(
        ch2["id"],
        {"actual_exit_state": {"location": "城门"}},
    )
    assert len(svc.list_settlements(ch2["id"])) == 1

    # Restore commit1: ch1 settlement survives, ch2 settlement is rolled back
    store.restore_commit(commit1["id"])
    assert [row["id"] for row in svc.list_settlements(ch1["id"])] == [s1["id"]]
    assert svc.list_settlements(ch2["id"]) == []

    # Verify restore_workflow_rows skips rows whose chapter_id no longer exists
    from backend.story_commit_protocol import restore_workflow_rows

    dangling_snapshot = dict(commit1_full["snapshot"])
    dangling_snapshot["settlements"] = [
        *commit1_full["snapshot"]["settlements"],
        {
            "id": "set_deleted_ch",
            "project_id": store.project_id,
            "chapter_id": "ch-nonexistent",
            "chapter_revision_id": "",
            "based_on_content_hash": "",
            "origin": "auto",
            "status": "settled",
            "payload": {"actual_exit_state": {"location": "废墟"}},
            "error_code": "",
            "error_message": "",
            "model": "m",
            "provider": "p",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        },
    ]
    with store._connect() as conn:
        restore_workflow_rows(
            store,
            conn,
            dangling_snapshot,
            entity_ids=set(),
            chapter_ids={ch1["id"], ch2["id"]},
            revision_ids=set(),
            proposal_ids=set(),
        )
    assert svc.list_settlements("ch-nonexistent") == []
    assert [row["id"] for row in svc.list_settlements(ch1["id"])] == [s1["id"]]

    # Cross-project settlement inside snapshot must be refused
    cross_snapshot = dict(commit1_full["snapshot"])
    cross_snapshot["settlements"] = [
        {**commit1_full["snapshot"]["settlements"][0], "project_id": "other-project"}
    ]
    with store._connect() as conn:
        with pytest.raises(StoryStateError, match="cross-project settlement"):
            restore_workflow_rows(
                store,
                conn,
                cross_snapshot,
                entity_ids=set(),
                chapter_ids={ch1["id"], ch2["id"]},
                revision_ids=set(),
                proposal_ids=set(),
            )


def test_run_chapter_settlement_happy_and_explicit_failures(tmp_path: Path, monkeypatch):
    from backend.story_continuity_service import ChapterSettlementService, SettlementError
    import backend.story_continuity_service as mod

    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    ch1, ch2 = chapters
    svc = ChapterSettlementService(store, notes_root=tmp_path)

    # Empty chapter -> explicit error
    empty_path = tmp_path / ch2["note_path"]
    empty_path.write_text("", encoding="utf-8")
    with pytest.raises(SettlementError) as exc_info:
        svc.run_chapter_settlement(ch2["id"])
    assert exc_info.value.code == "chapter_content_empty"

    # Missing chapter -> explicit error
    with pytest.raises(SettlementError) as exc_info:
        svc.run_chapter_settlement("missing-ch")
    assert exc_info.value.code == "chapter_not_found"

    # Happy path with markdown ```json fence
    _adopt_chapter_blueprint(
        store.blueprint_service(),
        ch1["id"],
        {"kind": "chapter", "title": "第1章", "continuity": {"exit_state": {"location": "酒肆"}}},
        "bp1",
    )
    fenced = (
        "```json\n"
        + json.dumps({
            "actual_exit_state": {
                "time_anchor": "三更",
                "location": "渡口茶棚",
                "pov_knowledge": ["发现带血账册"],
                "open_threads": ["船底三声叩击"],
                "emotional_state": "警觉",
                "hook": "船底响起三声叩击",
            },
            "deviations": ["未前往酒肆，改在渡口茶棚收束"],
            "new_facts": ["账册染血"],
            "resolved_threads": [],
        }, ensure_ascii=False)
        + "\n```"
    )
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": fenced, "model": "test-model", "provider": "test-provider"},
    )
    settled = svc.run_chapter_settlement(ch1["id"])
    assert settled["origin"] == "auto"
    assert settled["status"] == "settled"
    assert settled["model"] == "test-model"
    assert settled["provider"] == "test-provider"
    assert settled["freshness"]["state"] == "fresh"
    assert settled["payload"]["actual_exit_state"]["location"] == "渡口茶棚"
    assert settled["payload"]["new_facts"] == ["账册染血"]

    # provider_unavailable -> failed row persisted + explicit exception
    def _unavail(*a, **kw):
        raise ModelCallError("provider_unavailable", "未配置模型", 503)

    monkeypatch.setattr(mod, "call_configured_model_text", _unavail)
    with pytest.raises(SettlementError) as exc_info:
        svc.run_chapter_settlement(ch1["id"])
    assert exc_info.value.code == "provider_unavailable"
    assert exc_info.value.record["status"] == "failed"
    assert exc_info.value.record["error_code"] == "provider_unavailable"

    # provider_timeout -> failed row persisted
    def _timeout(*a, **kw):
        raise ModelCallError("provider_timeout", "请求超时", 504)

    monkeypatch.setattr(mod, "call_configured_model_text", _timeout)
    with pytest.raises(SettlementError) as exc_info:
        svc.run_chapter_settlement(ch1["id"])
    assert exc_info.value.code == "provider_timeout"
    assert exc_info.value.record["status"] == "failed"

    # invalid JSON -> failed row persisted
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": "这不是JSON", "model": "m", "provider": "p"},
    )
    with pytest.raises(SettlementError) as exc_info:
        svc.run_chapter_settlement(ch1["id"])
    assert exc_info.value.code == "settlement_invalid_output"
    assert exc_info.value.record["status"] == "failed"

    # Verify history is append-only (1 settled + 3 failed = 4)
    history = svc.list_settlements(ch1["id"])
    assert len(history) == 4
    assert [r["status"] for r in history] == ["failed", "failed", "failed", "settled"]
    # Effective settlement ignores failed rows!
    assert svc.get_effective_settlement(ch1["id"])["id"] == settled["id"]


def test_effective_settlement_precedence_freshness_and_handoff_wiring(tmp_path: Path, monkeypatch):
    from backend.story_continuity_service import ChapterSettlementService
    import backend.story_continuity_service as mod

    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    ch1, ch2 = chapters
    svc = ChapterSettlementService(store, notes_root=tmp_path)
    bp_svc = store.blueprint_service()

    # Blueprint exit_state baseline
    rev1 = _adopt_chapter_blueprint(
        bp_svc,
        ch1["id"],
        {"kind": "chapter", "title": "第1章", "continuity": {"exit_state": {"location": "蓝图茶棚"}}},
        "ch1_bp",
    )
    h0 = resolve_predecessor_handoff(store, ch2["id"])
    assert h0["source_kind"] == "blueprint_exit"
    assert h0["exit_state"]["location"] == "蓝图茶棚"

    # Auto settled beats blueprint exit_state
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps({
                "actual_exit_state": {"time_anchor": "三更", "location": "自动码头"},
                "deviations": ["改在码头结束"],
                "new_facts": ["发现火漆信"],
                "resolved_threads": [],
            }, ensure_ascii=False),
            "model": "m",
            "provider": "p",
        },
    )
    auto_row = svc.run_chapter_settlement(ch1["id"])
    h1 = resolve_predecessor_handoff(store, ch2["id"])
    assert h1["source_kind"] == "auto_settlement"
    assert h1["settlement_id"] == auto_row["id"]
    assert h1["exit_state"]["location"] == "自动码头"
    assert h1["settlement_stale"] is False
    assert h1["new_facts"] == ["发现火漆信"]
    assert h1["deviations"] == ["改在码头结束"]

    # Prompt reflects auto settlement & new facts / deviations
    prompt = format_continuity_prompt({}, h1, {"state": "unlinked", "reason": ""})
    assert "自动结算" in prompt
    assert "发现火漆信" in prompt
    assert "改在码头结束" in prompt

    # Author edited beats auto settled
    author_row = svc.save_author_settlement(
        ch1["id"],
        {"actual_exit_state": {"time_anchor": "破晓", "location": "作者修正暗巷"}},
    )
    h2 = resolve_predecessor_handoff(store, ch2["id"])
    assert h2["source_kind"] == "author_settlement"
    assert h2["settlement_id"] == author_row["id"]
    assert h2["exit_state"]["location"] == "作者修正暗巷"
    prompt_author = format_continuity_prompt({}, h2, {"state": "aligned", "reason": ""})
    assert "作者修正结算" in prompt_author

    # Stage a ch2 proposal anchored to author_row
    target2 = bp_svc.current(f"chapter:{ch2['id']}")["target_ref"]
    staged = bp_svc.stage_proposal(
        target_snapshot=target2,
        content={
            "kind": "chapter",
            "title": "第2章",
            "continuity": {
                "inherits_from": {
                    "chapter_id": ch1["id"],
                    "blueprint_revision_id": rev1["revision_id"],
                    "settlement_id": author_row["id"],
                },
                "entry_state": {"location": "作者修正暗巷"},
            },
        },
        source={"kind": "agent_tool_call", "id": "call_s1", "hash": "hs1", "session_id": "s1"},
        operation_id="op:stage:ch2:s1",
    )
    assert bp_svc.draft(staged["proposal"]["id"])["freshness"]["state"] == "fresh"

    # Now update ch1 body -> previous settlements become stale
    adapter = ChapterDocumentAdapter(tmp_path, store)
    cur_ch1 = adapter.get(ch1["id"], include_content=True)
    adapter.update(
        ch1["id"],
        expected_revision_id=cur_ch1["current_revision_id"],
        content="新正文：林夜转身返回城西酒肆。",
        content_supplied=True,
    )
    stale_eff = svc.get_effective_settlement(ch1["id"])
    assert stale_eff["id"] == author_row["id"]
    assert stale_eff["freshness"]["state"] == "stale"
    assert stale_eff["freshness"]["reason"] in {"chapter_revision_changed", "content_hash_changed"}

    h_stale = resolve_predecessor_handoff(store, ch2["id"])
    assert h_stale["settlement_stale"] is True
    assert h_stale["settlement_freshness"]["state"] == "stale"

    # A new fresh auto settlement beats the older stale author settlement!
    auto_fresh = svc.run_chapter_settlement(ch1["id"])
    assert svc.get_effective_settlement(ch1["id"])["id"] == auto_fresh["id"]
    # And the previously staged proposal for ch2 is now stale due to settlement_updated!
    draft_after = bp_svc.draft(staged["proposal"]["id"])
    assert draft_after["freshness"]["state"] == "stale"
    assert "章末回顾" in draft_after["freshness"]["reason"]


def test_run_settlements_batch_skips_settled_empty_and_stops_on_provider_unavailable(
    tmp_path: Path, monkeypatch
):
    from backend.story_continuity_service import ChapterSettlementService
    import backend.story_continuity_service as mod

    store, chapters = _make_store_with_chapters(tmp_path, count=4)
    ch1, ch2, ch3, ch4 = chapters
    (tmp_path / ch2["note_path"]).write_text("   ", encoding="utf-8")
    svc = ChapterSettlementService(store, notes_root=tmp_path)

    # Pre-settle ch1 so it is skipped when only_missing=True
    svc.save_author_settlement(ch1["id"], {"actual_exit_state": {"location": "已结算"}})

    call_count = 0

    def _model(*a, **kw):
        nonlocal call_count
        call_count += 1
        raise ModelCallError("provider_unavailable", "无可用模型", 503)

    monkeypatch.setattr(mod, "call_configured_model_text", _model)
    result = svc.run_settlements_batch(only_missing=True, limit=99)
    assert result["limit"] == 12  # clamped
    assert result["total_settled"] == 0
    assert result["total_skipped"] == 2
    assert result["total_failed"] == 2
    assert call_count == 1  # stopped immediately after first provider_unavailable!
    by_id = {item["chapter_id"]: item for item in result["items"]}
    assert by_id[ch1["id"]]["reason"] == "already_settled"
    assert by_id[ch2["id"]]["reason"] == "chapter_content_empty"
    assert by_id[ch3["id"]]["code"] == "provider_unavailable"
    assert by_id[ch4["id"]]["code"] == "provider_unavailable"


def test_write_chapter_records_pending_settlement_non_blocking(tmp_path: Path, monkeypatch):
    from backend.story_continuity_service import ChapterSettlementService
    import backend.story_continuity_service as mod

    from backend.story_documents import content_fingerprint

    store, chapters = _make_store_with_chapters(tmp_path, count=1)
    ch1 = chapters[0]
    adapter = ChapterDocumentAdapter(tmp_path, store)
    cur = adapter.get(ch1["id"], include_content=True)

    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": ch1["id"]},
        approval_baseline={
            "file_fingerprint": content_fingerprint(cur["content"]),
            "chapter_revision_id": cur["current_revision_id"],
            "record_updated_at": cur["updated_at"],
        },
        operation_id="op-write-1",
    )
    res = _invoke_tool(
        "write_chapter",
        ctx,
        {"chapter_id": ch1["id"], "content": "全新写入的正文。", "expected_revision_id": cur["current_revision_id"]},
    )
    assert res["status"] == "committed"
    assert res["settlement_status"] == "pending"

    svc = ChapterSettlementService(store, notes_root=tmp_path)
    latest = svc.get_latest_settlement(ch1["id"])
    assert latest is not None
    assert latest["status"] == "pending"
    assert latest["origin"] == "auto"

    # Even if settlement hook raises, write_chapter MUST still succeed!
    cur2 = adapter.get(ch1["id"], include_content=True)

    def _boom(*a, **kw):
        raise RuntimeError("settlement db locked")

    monkeypatch.setattr(mod.ChapterSettlementService, "record_pending_settlement", _boom)
    ctx2 = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t2",
        run_id="r2",
        attempt_id="a2",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": ch1["id"]},
        approval_baseline={
            "file_fingerprint": cur2["content_hash"],
            "chapter_revision_id": cur2["current_revision_id"],
            "record_updated_at": cur2["updated_at"],
        },
        operation_id="op-write-2",
    )
    res2 = _invoke_tool(
        "write_chapter",
        ctx2,
        {"chapter_id": ch1["id"], "content": "再次写入正文。", "expected_revision_id": cur2["current_revision_id"]},
    )
    assert res2["status"] == "committed"
    assert res2["settlement_status"] == "skipped"


def test_http_settlement_routes_and_patch_hook(monkeypatch, tmp_path: Path):
    import backend.story_continuity_service as mod

    client, _ = _setup_client(monkeypatch, tmp_path, project_id="settle-http")
    c1 = client.post(
        "/api/story/chapters?project_id=settle-http",
        json={"note_path": "chapters/01.md", "title": "第一章", "content": "初版正文。"},
    ).json()
    c2 = client.post(
        "/api/story/chapters?project_id=settle-http",
        json={"note_path": "chapters/02.md", "title": "第二章", "content": "第二章正文。"},
    ).json()

    # PATCH with content records pending settlement without failing
    patched = client.patch(
        f"/api/story/chapters/{c1['id']}?project_id=settle-http",
        json={"content": "修订后正文：林夜抵达北门。", "expected_revision_id": c1["current_revision_id"]},
    )
    assert patched.status_code == 200, patched.text

    got = client.get(f"/api/story/chapters/{c1['id']}/settlement?project_id=settle-http")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["effective_settlement"] is None
    assert body["latest_settlement"]["status"] == "pending"

    # Run settlement -> failure returns explicit HTTP error + detail
    def _fail(*a, **kw):
        raise ModelCallError("provider_unavailable", "没有可用模型", 503)

    monkeypatch.setattr(mod, "call_configured_model_text", _fail)
    failed = client.post(f"/api/story/chapters/{c1['id']}/settlement/run?project_id=settle-http")
    assert failed.status_code == 503
    assert failed.json()["detail"]["code"] == "provider_unavailable"
    assert failed.json()["detail"]["settlement"]["status"] == "failed"

    # Run settlement -> success
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps({
                "actual_exit_state": {"location": "北门", "hook": "城门关闭"},
                "deviations": [],
                "new_facts": ["北门戒严"],
                "resolved_threads": [],
            }, ensure_ascii=False),
            "model": "stub",
            "provider": "openai",
        },
    )
    ran = client.post(f"/api/story/chapters/{c1['id']}/settlement/run?project_id=settle-http")
    assert ran.status_code == 200, ran.text
    assert ran.json()["settlement"]["status"] == "settled"
    assert ran.json()["settlement"]["payload"]["actual_exit_state"]["location"] == "北门"

    # Save author edited settlement
    saved = client.put(
        f"/api/story/chapters/{c1['id']}/settlement?project_id=settle-http",
        json={"actual_exit_state": {"location": "北门城楼", "hook": "号角响起"}, "new_facts": ["烽火点燃"]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["settlement"]["status"] == "author_edited"

    # Batch run skips c1 (already settled) and runs c2
    batch = client.post(
        "/api/story/chapters/settlements/batch?project_id=settle-http",
        json={"only_missing": True, "limit": 6},
    )
    assert batch.status_code == 200, batch.text
    bdata = batch.json()
    assert bdata["total_settled"] == 1
    assert bdata["total_skipped"] == 1
    assert bdata["total_failed"] == 0
    by_id = {item["chapter_id"]: item for item in bdata["items"]}
    assert by_id[c1["id"]]["reason"] == "already_settled"
    assert by_id[c2["id"]]["status"] == "settled"


def test_agent_settlement_tools_scope_and_no_adopt(tmp_path: Path, monkeypatch):
    import backend.story_continuity_service as mod

    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    ch1, ch2 = chapters
    registry = build_story_tool_registry()
    names = {tool.name for tool in registry.definitions()}
    assert "read_chapter_settlement" in names
    assert "run_chapter_settlement" in names
    assert not any("adopt" in name and "blueprint" in name for name in names)

    ctx_ch1 = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": ch1["id"], "scope": "author"},
    )

    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps({
                "actual_exit_state": {"location": "渡口", "hook": "三声叩击"},
                "deviations": [],
                "new_facts": ["账册湿透"],
                "resolved_threads": [],
            }, ensure_ascii=False),
            "model": "m",
            "provider": "p",
        },
    )
    run_res = _invoke_tool("run_chapter_settlement", ctx_ch1, {})
    assert run_res["status"] == "settled"
    assert run_res["settlement"]["payload"]["new_facts"] == ["账册湿透"]

    read_res = _invoke_tool("read_chapter_settlement", ctx_ch1, {})
    assert read_res["chapter_id"] == ch1["id"]
    assert read_res["effective_settlement"]["id"] == run_res["settlement"]["id"]

    # Cross-chapter access blocked by chapter scope!
    with pytest.raises(ToolRejected):
        _invoke_tool("read_chapter_settlement", ctx_ch1, {"chapter_id": ch2["id"]})
    with pytest.raises(ToolRejected):
        _invoke_tool("run_chapter_settlement", ctx_ch1, {"chapter_id": ch2["id"]})
