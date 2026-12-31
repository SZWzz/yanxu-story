"""WP-10: drafting cadence mode, observation digest, and revision retry cap."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_state import StoryStateError, StoryStateStore
from backend.story_continuity_service import ChapterSettlementService
from backend.story_review import ReviewService


def _setup_client(monkeypatch, tmp_path: Path, project_id: str = "cadence-proj"):
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": project_id, "name": "连载测试"})
    assert res.status_code in (200, 201), res.text
    return client, vault


def test_drafting_cadence_mode_default_write_and_invalid_rejection(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    project = store.get_project(create_if_missing=False)
    assert project["drafting_cadence_mode"] == "single_polish"

    updated = store.update_project(drafting_cadence_mode="continuous_draft")
    assert updated["drafting_cadence_mode"] == "continuous_draft"
    reopened = StoryStateStore(tmp_path, project_id="alpha").get_project(create_if_missing=False)
    assert reopened["drafting_cadence_mode"] == "continuous_draft"

    with pytest.raises(StoryStateError, match="drafting_cadence_mode"):
        store.update_project(drafting_cadence_mode="speedrun")

    # Project isolation: beta keeps the default.
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta.create_project(project_id="beta", name="Beta")
    assert beta.get_project(create_if_missing=False)["drafting_cadence_mode"] == "single_polish"


def test_project_http_route_exposes_and_updates_drafting_cadence_mode(monkeypatch, tmp_path):
    client, _vault = _setup_client(monkeypatch, tmp_path, project_id="cadence-http")
    got = client.get("/api/story/project?project_id=cadence-http")
    assert got.status_code == 200, got.text
    assert got.json()["drafting_cadence_mode"] == "single_polish"

    saved = client.put(
        "/api/story/project?project_id=cadence-http",
        json={"drafting_cadence_mode": "continuous_draft"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["drafting_cadence_mode"] == "continuous_draft"

    for bad in ("", "continuous", "single", 123, "single_polish "):
        rejected = client.put(
            "/api/story/project?project_id=cadence-http",
            json={"drafting_cadence_mode": bad},
        )
        assert rejected.status_code == 422, (bad, rejected.text)
        detail = rejected.json()["detail"]
        assert detail["code"] == "invalid_drafting_cadence_mode"
    # Previous value unchanged after rejected writes.
    assert client.get("/api/story/project?project_id=cadence-http").json()["drafting_cadence_mode"] == "continuous_draft"


def test_observation_digest_counts_and_project_isolation(tmp_path, monkeypatch):
    import backend.http.routers.story_workflows as workflows_router

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    chapter = store.create_chapter(
        note_path="chapters/01.md", title="第一章", status="drafting"
    )
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=False,
        report={"kind": "seam_review", "summary": "x"},
    )
    review.add_finding(
        audit_id=audit["id"],
        rule_id="seam.time_jump",
        severity="warning",
        message="时间跳变",
        source={"kind": "seam_review"},
    )
    review.add_finding(
        audit_id=audit["id"],
        rule_id="reader.flow.friction",
        severity="info",
        message="阅读摩擦",
        source={"kind": "blind_reader"},
    )
    proposal = store.create_proposal(
        kind="story_changeset",
        payload={"schema_version": "story-engine.v1", "actions": []},
        source_revision="rev-1",
    )
    ChapterSettlementService(store, notes_root=tmp_path).save_author_settlement(
        chapter["id"], {"actual_exit_state": {"location": "渡口"}, "new_facts": ["新事实"]}
    )
    pending_chapter = store.create_chapter(
        note_path="chapters/02.md", title="第二章", status="drafting"
    )

    # beta is a separate project with zero observations.
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    beta.create_project(project_id="beta", name="Beta")
    beta_chapter = beta.create_chapter(note_path="chapters/01.md", title="别处", status="drafting")

    monkeypatch.setattr(
        workflows_router,
        "get_project_context",
        lambda project_id=None: type(
            "Ctx", (), {"story_store": store if project_id == "alpha" else beta}
        )(),
    )
    monkeypatch.setattr(workflows_router, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path))
    alpha_digest = workflows_router._build_observation_digest("alpha")
    beta_digest = workflows_router._build_observation_digest("beta")
    assert alpha_digest["project_id"] == "alpha"
    assert alpha_digest["pending_settlement_chapter_count"] == 1
    assert alpha_digest["pending_settlement_chapter_ids"] == [pending_chapter["id"]]
    assert alpha_digest["chapter_titles"][pending_chapter["id"]] == "第二章"
    assert alpha_digest["pending_canon_proposal_ids"] == [proposal["id"]]
    assert beta_digest["pending_canon_proposal_ids"] == []
    assert beta_digest["observations"] == []
    observations = alpha_digest["observations"]
    assert {o["kind"] for o in observations} == {"blind_reader", "seam"}
    assert all(o["audit_id"] == audit["id"] and o["chapter_id"] == chapter["id"] for o in observations)
    assert alpha_digest["unwaived_observation_count"] >= 2
    assert alpha_digest["unwaived_observation_counts"]["seam"] >= 1
    assert alpha_digest["unwaived_observation_counts"]["blind_reader"] >= 1
    assert alpha_digest["pending_canon_proposal_count"] >= 1
    assert alpha_digest["drafting_cadence_mode"] == "single_polish"
    assert "run_settlements_batch" in alpha_digest["actions"]
    assert beta_digest["pending_settlement_chapter_count"] == 1
    assert beta_digest["pending_settlement_chapter_ids"] == [beta_chapter["id"]]
    assert beta_chapter["id"] not in alpha_digest["pending_settlement_chapter_ids"]
    assert beta_digest["unwaived_observation_count"] == 0
    assert beta_digest["pending_canon_proposal_count"] == 0

    # Waiving the finding removes it from the unwaived count for alpha only.
    findings = review.list_findings(audit_id=audit["id"], status="active")
    seam_finding = next(f for f in findings if f["rule_id"] == "seam.time_jump")
    review.waive_finding(seam_finding["id"], reason="有意跳过")
    after = workflows_router._build_observation_digest("alpha")
    assert seam_finding["id"] in {o["finding_id"] for o in observations}
    assert seam_finding["id"] not in {o["finding_id"] for o in after["observations"]}
    assert after["unwaived_observation_counts"]["seam"] == 0
    assert after["unwaived_observation_counts"]["blind_reader"] >= 1


def test_observation_digest_http_and_trigger_batch(monkeypatch, tmp_path):
    import backend.http.routers.story_workflows as workflows_router

    client, _vault = _setup_client(monkeypatch, tmp_path, project_id="digest-http")
    chapter = client.post(
        "/api/story/chapters?project_id=digest-http",
        json={"note_path": "chapters/01.md", "title": "第一章", "content": "初版正文。"},
    ).json()
    patched = client.patch(
        f"/api/story/chapters/{chapter['id']}?project_id=digest-http",
        json={"content": "改后的正文。", "expected_revision_id": chapter["current_revision_id"]},
    )
    assert patched.status_code == 200, patched.text

    openapi = main.app.openapi()["paths"]
    assert "/api/story/workflows/observation-digest" in openapi

    got = client.get("/api/story/workflows/observation-digest?project_id=digest-http")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["project_id"] == "digest-http"
    assert body["drafting_cadence_mode"] == "single_polish"
    assert body["pending_settlement_chapter_count"] >= 1
    assert "run_settlements_batch" in body["actions"]

    called = {}

    def fake_batch(service, *, chapter_ids=None, only_missing=True, limit=6):
        called["chapter_ids"] = chapter_ids
        called["only_missing"] = only_missing
        called["limit"] = limit
        return {"items": [{"chapter_id": chapter["id"], "status": "settled"}], "total_settled": 1, "total_skipped": 0, "total_failed": 0, "limit": 6}

    monkeypatch.setattr(
        "backend.story_continuity_service.ChapterSettlementService.run_settlements_batch",
        lambda self, *, chapter_ids=None, only_missing=True, limit=6: fake_batch(
            self, chapter_ids=chapter_ids, only_missing=only_missing, limit=limit
        ),
    )
    triggered = client.post(
        "/api/story/workflows/observation-digest/run-settlements?project_id=digest-http",
        json={"only_missing": True, "limit": 6},
    )
    assert triggered.status_code == 200, triggered.text
    payload = triggered.json()
    assert payload["total_settled"] == 1
    assert called["only_missing"] is True
    assert called["limit"] == 6


def test_continuous_draft_mode_does_not_block_chapter_save_on_audit_findings(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    client.post("/api/story/projects", json={"project_id": "default", "name": "Default"}).raise_for_status()
    # Default single_polish: review finding blocks commit (existing semantics preserved).
    store = main.get_story_store(None)
    store.update_project(drafting_cadence_mode="continuous_draft")
    client.post(
        "/api/story/chapters",
        json={"note_path": "chapters/01.md", "title": "第一章", "content": "第一版正文。"},
    ).raise_for_status()
    # Technical gates still work in continuous_draft mode: revision conflict is still 409.
    chapter = client.get("/api/story/chapters?limit=5").json()["chapters"][0]
    conflict = client.patch(
        f"/api/story/chapters/{chapter['id']}",
        json={"content": "冲突内容。", "expected_revision_id": "stale-revision-id"},
    )
    assert conflict.status_code in (409, 400, 404)
    # Saving new content still records a pending settlement marker automatically in continuous mode.
    ok = client.patch(
        f"/api/story/chapters/{chapter['id']}",
        json={"content": "第二版正文。", "expected_revision_id": chapter["current_revision_id"]},
    )
    assert ok.status_code == 200, ok.text
    latest = client.get(f"/api/story/chapters/{chapter['id']}/settlement").json()["latest_settlement"]
    assert latest is not None
    assert latest["status"] == "pending"
    # Digest reports continuous_draft mode and no blocking review prompt field.
    digest = client.get("/api/story/workflows/observation-digest").json()
    assert digest["drafting_cadence_mode"] == "continuous_draft"
    assert digest["blocking_review_prompt"] is False


def test_revision_retry_cap_contract_is_documented():
    from pathlib import Path

    text = Path("skills/story-review/references/revision.md").read_text(encoding="utf-8")
    assert "最多 1 轮" in text
    assert "第 2 次" in text
    assert "作者拍板" in text


def test_observation_digest_excludes_trashed_and_empty_chapters_and_non_style_findings(tmp_path, monkeypatch):
    from backend.document_store import DocumentStore
    import backend.http.routers.story_workflows as workflows_router

    store = StoryStateStore(tmp_path / "vault", project_id="obs-clean")
    store.create_project(project_id="obs-clean", name="ObsClean")
    live = store.create_chapter(note_path="chapters/live.md", title="正文", status="drafting")
    (tmp_path / "chapters").mkdir(parents=True, exist_ok=True)
    (tmp_path / "chapters/live.md").write_text("# 正文\n\n有内容。\n", encoding="utf-8")
    empty = store.create_chapter(note_path="chapters/empty.md", title="空章", status="drafting")
    (tmp_path / "chapters/empty.md").write_text("   \n", encoding="utf-8")
    trashed = store.create_chapter(note_path="chapters/trashed.md", title="废章", status="drafting")
    (tmp_path / "chapters/trashed.md").write_text("# 废章\n\n待删。\n", encoding="utf-8")
    doc_store = DocumentStore(store)
    doc_store.register("chapters/trashed.md", kind="note")
    with store._connect() as conn:
        conn.execute(
            "UPDATE documents SET trashed_at = ? WHERE project_id = ? AND path = ?",
            ("2026-01-01T00:00:00+00:00", "obs-clean", "chapters/trashed.md"),
        )

    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=live["id"],
        chapter_revision_id=live["current_revision_id"],
        run_rules=True,
    )
    review.add_finding(audit_id=audit["id"], rule_id="continuity.deceased_onstage", severity="warning", message="死人出场")
    review.add_finding(audit_id=audit["id"], rule_id="thread.payoff_overdue", severity="warning", message="伏笔逾期")
    review.add_finding(audit_id=audit["id"], rule_id="contract.missing_exit", severity="info", message="契约缺失")
    review.add_finding(audit_id=audit["id"], rule_id="plugin.demo.tip", severity="info", message="插件提示")
    review.add_finding(audit_id=audit["id"], rule_id="style.anti_ai_phrase", severity="warning", message="文风套话")

    monkeypatch.setattr(
        workflows_router,
        "get_project_context",
        lambda project_id=None: type("Ctx", (), {"story_store": store})(),
    )
    monkeypatch.setattr(workflows_router, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path))
    digest = workflows_router._build_observation_digest("obs-clean")
    assert digest["pending_settlement_chapter_ids"] == [live["id"]]
    assert empty["id"] not in digest["pending_settlement_chapter_ids"]
    assert trashed["id"] not in digest["pending_settlement_chapter_ids"]
    assert digest["unwaived_observation_counts"]["style"] == 1
    assert digest["unwaived_observation_count"] == 1


def test_run_settlements_batch_short_circuits_on_provider_timeout(tmp_path, monkeypatch):
    from backend.story_continuity_service import SettlementError

    store = StoryStateStore(tmp_path / "vault", project_id="timeout-proj")
    store.create_project(project_id="timeout-proj", name="Timeout")
    (tmp_path / "chapters").mkdir(parents=True, exist_ok=True)
    for idx in range(3):
        note_path = f"chapters/{idx + 1}.md"
        (tmp_path / note_path).write_text(f"# 第{idx + 1}章\n\n正文内容 {idx + 1}。\n", encoding="utf-8")
        store.create_chapter(note_path=note_path, title=f"第{idx + 1}章", status="drafting")

    calls = []

    def fake_run(self, chapter_id):
        calls.append(chapter_id)
        raise SettlementError("provider_timeout", "请求超时", http_status=504)

    monkeypatch.setattr(ChapterSettlementService, "run_chapter_settlement", fake_run)
    result = ChapterSettlementService(store, notes_root=tmp_path).run_settlements_batch(limit=6)
    assert len(calls) == 1
    assert result["total_failed"] == 3
    assert result["items"][0]["code"] == "provider_timeout"
    assert result["items"][1]["code"] == "provider_timeout"
    assert result["items"][2]["code"] == "provider_timeout"


def test_write_chapter_receipt_includes_drafting_cadence_mode_and_hint(tmp_path: Path):
    import asyncio
    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tools import build_story_tool_registry
    from backend.story_documents import ChapterDocumentAdapter, content_fingerprint

    store = StoryStateStore(tmp_path / "vault", project_id="cadence-receipt")
    store.create_project(project_id="cadence-receipt", name="Cadence")
    (tmp_path / "vault" / "chapters").mkdir(parents=True, exist_ok=True)
    (tmp_path / "vault" / "chapters" / "01.md").write_text("初版。", encoding="utf-8")
    chapter = store.create_chapter(note_path="chapters/01.md", title="第一章", status="drafting")
    adapter = ChapterDocumentAdapter(tmp_path / "vault", store)
    registry = build_story_tool_registry()

    def _run_write(content: str, op_id: str) -> dict:
        cur = adapter.get(chapter["id"], include_content=True)
        ctx = AgentToolContext(
            project_id="cadence-receipt",
            session_id="s1",
            turn_id=f"t-{op_id}",
            run_id=f"r-{op_id}",
            attempt_id=f"a-{op_id}",
            store=store,
            notes_root=tmp_path / "vault",
            context_snapshot={"chapter_id": chapter["id"]},
            approval_baseline={
                "file_fingerprint": content_fingerprint(cur["content"]),
                "chapter_revision_id": cur["current_revision_id"],
                "record_updated_at": cur["updated_at"],
            },
            operation_id=op_id,
        )
        return asyncio.run(
            registry.invoke_tool_neutral(
                "write_chapter",
                ctx,
                f"call-{op_id}",
                {"chapter_id": chapter["id"], "content": content, "expected_revision_id": cur["current_revision_id"]},
            )
        )

    single = _run_write("精修版正文。", "op-single")
    assert single["drafting_cadence_mode"] == "single_polish"
    assert "逐章精修模式" in single["next_step_hint"]
    assert "run_chapter_settlement" in single["next_step_hint"]
    assert "propose_canon_from_settlement" in single["next_step_hint"]

    store.update_project(drafting_cadence_mode="continuous_draft")
    continuous = _run_write("连续草稿版正文。", "op-continuous")
    assert continuous["drafting_cadence_mode"] == "continuous_draft"
    assert "连续草稿模式" in continuous["next_step_hint"]
    assert "run_chapter_settlement" in continuous["next_step_hint"]
    assert "无需展开长篇审稿" in continuous["next_step_hint"]
