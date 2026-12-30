"""Phase 3 TDD tests: chapter seam review, deterministic rules, waivers, HTTP, and agent tool."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_model_call import ModelCallError
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


def _make_store_with_chapters(
    tmp_path: Path,
    project_id: str = "alpha",
    bodies: list[str] | None = None,
):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    chapters_dir = tmp_path / "章节"
    chapters_dir.mkdir(exist_ok=True)
    texts = bodies or [
        "# 第一章\n\n深夜暴雨，林夜左臂受伤，在渡口茶棚抓紧带血的账册，船底忽然响起三声叩击。",
        "# 第二章\n\n林夜在渡口茶棚听着三声叩击，左臂渗血未止，立刻将账册藏进衣襟。",
    ]
    chapters = []
    for idx, body in enumerate(texts, start=1):
        note_path = f"章节/{idx:02d}.md"
        (tmp_path / note_path).write_text(body, encoding="utf-8")
        chapters.append(store.create_chapter(note_path=note_path, title=f"第{idx}章"))
    return store, chapters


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


def _invoke_tool(name: str, context: AgentToolContext, args: dict):
    registry = build_story_tool_registry()
    tool = registry.get(name)
    assert tool is not None, f"tool {name} not registered"
    result = tool.handler(context, tool.args_model(**args))
    return asyncio.run(result) if asyncio.iscoroutine(result) else result


def _setup_client(monkeypatch, tmp_path: Path, project_id: str = "seam-http") -> tuple[TestClient, Path]:
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": project_id, "name": "接缝审稿测试"})
    assert res.status_code in (200, 201), res.text
    return client, vault


def test_deterministic_seam_findings_via_review_audit_and_legacy_chapters_clean(tmp_path: Path):
    from backend.story_continuity_service import ChapterSettlementService

    store, chapters = _make_store_with_chapters(tmp_path)
    ch1, ch2 = chapters
    review = ReviewService(store, notes_root=tmp_path)

    # Legacy chapters without continuity must emit ZERO seam findings.
    legacy_audit = review.create_audit(
        chapter_id=ch2["id"],
        chapter_revision_id=ch2["current_revision_id"],
        run_rules=True,
    )
    legacy_rules = {f["rule_id"] for f in legacy_audit["findings"]}
    assert "seam.predecessor_stale" not in legacy_rules
    assert "seam.entry_missing_anchors" not in legacy_rules

    # Adopt ch1 blueprint with exit_state and ch2 blueprint referencing it with missing anchors -> entry_drift.
    bp = store.blueprint_service()
    ch1_rev = _adopt_chapter_blueprint(
        bp,
        ch1["id"],
        {
            "kind": "chapter",
            "title": "第1章",
            "purpose": "",
            "goals": [],
            "direction": "",
            "outline": [],
            "conflict_and_emotion": "",
            "author_notes": "",
            "pov_entity_id": None,
            "participant_entity_ids": [],
            "references": [],
            "thread_plans": [],
            "continuity": {
                "exit_state": {
                    "time_anchor": "三更暴雨",
                    "location": "渡口茶棚",
                    "open_threads": ["船底三声叩击"],
                }
            },
        },
        "ch1-v1",
    )
    _adopt_chapter_blueprint(
        bp,
        ch2["id"],
        {
            "kind": "chapter",
            "title": "第2章",
            "purpose": "",
            "goals": [],
            "direction": "",
            "outline": [],
            "conflict_and_emotion": "",
            "author_notes": "",
            "pov_entity_id": None,
            "participant_entity_ids": [],
            "references": [],
            "thread_plans": [],
            "continuity": {
                "inherits_from": {
                    "chapter_id": ch1["id"],
                    "blueprint_revision_id": ch1_rev["revision_id"],
                },
                "transition_mode": "direct",
                "entry_state": {
                    "emotional_state": "戒备",
                },
            },
        },
        "ch2-v1",
    )
    drift_audit = review.create_audit(
        chapter_id=ch2["id"],
        chapter_revision_id=ch2["current_revision_id"],
        run_rules=True,
    )
    drift_rules = [f for f in drift_audit["findings"] if f["rule_id"] == "seam.entry_missing_anchors"]
    assert len(drift_rules) == 1
    assert drift_rules[0]["severity"] == "warning"
    assert drift_rules[0]["source"]["kind"] == "seam_deterministic"
    assert drift_rules[0]["source"]["prev_chapter_id"] == ch1["id"]

    # Adding a newer settlement on ch1 triggers seam.predecessor_stale on ch2.
    ChapterSettlementService(store, notes_root=tmp_path).save_author_settlement(
        ch1["id"],
        {
            "actual_exit_state": {
                "time_anchor": "四更",
                "location": "城南码头",
                "open_threads": ["黑衣人"],
            }
        },
    )
    stale_audit = review.create_audit(
        chapter_id=ch2["id"],
        chapter_revision_id=ch2["current_revision_id"],
        run_rules=True,
    )
    stale_rules = [f for f in stale_audit["findings"] if f["rule_id"] == "seam.predecessor_stale"]
    assert len(stale_rules) == 1
    assert stale_rules[0]["source"]["continuity_state"] == "settlement_updated"


def test_run_seam_review_happy_path_persists_audit_findings_and_quotes(tmp_path: Path, monkeypatch):
    import backend.story_seam_review as mod

    store, chapters = _make_store_with_chapters(
        tmp_path,
        bodies=[
            "三更暴雨，林夜左臂受伤，在渡口茶棚抓紧带血的账册，船底响起三声叩击。",
            "正午艳阳，林夜坐在官府正堂喝茶，双臂完好无损，完全不记得账册之事。",
        ],
    )
    ch1, ch2 = chapters
    captured: dict = {}

    def fake_model(*args, **kwargs):
        captured["system_prompt"] = kwargs["system_prompt"]
        captured["user_prompt"] = kwargs["user_prompt"]
        return {
            "text": json.dumps(
                {
                    "summary": "存在明显时间与状态跳变。",
                    "findings": [
                        {
                            "rule_id": "seam.time_jump",
                            "severity": "warning",
                            "message": "从三更暴雨突兀跳至正午艳阳，缺少时间过渡。",
                            "prev_quote": "三更暴雨，林夜左臂受伤",
                            "curr_quote": "正午艳阳，林夜坐在官府正堂喝茶",
                            "suggestion": "补充时间流逝或将过渡方式设为时间跳跃。",
                        },
                        {
                            "rule_id": "seam.state_mismatch",
                            "severity": "error",
                            "message": "左臂伤势与账册记忆在无交代下凭空消失。",
                            "prev_quote": "林夜左臂受伤，在渡口茶棚抓紧带血的账册",
                            "curr_quote": "双臂完好无损，完全不记得账册之事",
                            "suggestion": "保持伤势连续性并交代账册去向。",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            "model": "test-model",
            "provider": "test-provider",
        }

    monkeypatch.setattr(mod, "call_configured_model_text", fake_model)

    result = mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert result["chapter_id"] == ch2["id"]
    assert result["prev_chapter_id"] == ch1["id"]
    assert result["prev_chapter_title"] == "第1章"
    assert result["summary"] == "存在明显时间与状态跳变。"
    assert result["model"] == "test-model"
    assert result["provider"] == "test-provider"
    assert len(result["findings"]) == 2
    assert result["suppressed_findings"] == []

    first = result["findings"][0]
    assert first["rule_id"] == "seam.time_jump"
    assert first["source"]["kind"] == "seam_review"
    assert first["source"]["prev_quote"] == "三更暴雨，林夜左臂受伤"
    assert first["source"]["curr_quote"] == "正午艳阳，林夜坐在官府正堂喝茶"
    assert first["source"]["prev_chapter_revision_id"] == ch1["current_revision_id"]
    assert first["source"]["curr_chapter_revision_id"] == ch2["current_revision_id"]

    # Prompt explicitly guards against false positives on cliffhangers and declared jumps.
    assert "悬念式断章" in captured["system_prompt"]
    assert "不算跳变" in captured["system_prompt"]

    # Latest seam review retrieves the persisted audit and findings.
    latest = mod.get_latest_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert latest is not None
    assert latest["audit_id"] == result["audit_id"]
    assert len(latest["findings"]) == 2


def test_run_seam_review_clean_suspense_pass(tmp_path: Path, monkeypatch):
    import backend.story_seam_review as mod

    store, chapters = _make_store_with_chapters(tmp_path)
    _, ch2 = chapters
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": "```json\n" + json.dumps({"summary": "章界承接自然，悬念延迟合理。", "findings": []}, ensure_ascii=False) + "\n```",
            "model": "m",
            "provider": "p",
        },
    )
    res = mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert res["findings"] == []
    assert res["summary"] == "章界承接自然，悬念延迟合理。"


def test_waiver_deduplication_and_re_report_after_revision_advance(tmp_path: Path, monkeypatch):
    import backend.story_seam_review as mod

    store, chapters = _make_store_with_chapters(tmp_path)
    ch1, ch2 = chapters

    payload = {
        "summary": "发现一处时间跳跃。",
        "findings": [
            {
                "rule_id": "seam.time_jump",
                "severity": "warning",
                "message": "时间从三更直接跳到次日清晨。",
                "prev_quote": "三更暴雨",
                "curr_quote": "清晨阳光",
                "suggestion": "如为有意跳跃可标记豁免。",
            }
        ],
    }
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps(payload, ensure_ascii=False),
            "model": "m",
            "provider": "p",
        },
    )

    first = mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert len(first["findings"]) == 1
    finding_id = first["findings"][0]["id"]

    # Author waives the finding as intentional jump.
    waiver = ReviewService(store, notes_root=tmp_path).waive_finding(
        finding_id, reason="有意跳跃/悬念留白"
    )
    assert waiver["finding_id"] == finding_id

    # Re-reading latest seam review reflects the waiver annotation.
    latest_after_waive = mod.get_latest_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert latest_after_waive is not None
    assert latest_after_waive["findings"][0]["waived"] is True
    assert latest_after_waive["findings"][0]["waivers"][0]["reason"] == "有意跳跃/悬念留白"

    # Second run on the SAME revisions suppresses the duplicate finding.
    second = mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert second["findings"] == []
    assert len(second["suppressed_findings"]) == 1
    assert second["suppressed_findings"][0]["rule_id"] == "seam.time_jump"
    assert second["suppressed_findings"][0]["waiver_id"] == waiver["id"]
    assert second["suppressed_findings"][0]["waiver_reason"] == "有意跳跃/悬念留白"

    # Advance ch2 revision: same finding must be reported again!
    from backend.story_documents import ChapterDocumentAdapter

    ChapterDocumentAdapter(tmp_path, store).update(
        ch2["id"],
        expected_revision_id=ch2["current_revision_id"],
        content="# 第二章\n\n清晨阳光，林夜推开茶棚木门，伤口隐隐作痛。",
        content_supplied=True,
        author="author",
    )
    third = mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert len(third["findings"]) == 1
    assert third["suppressed_findings"] == []


def test_explicit_prev_chapter_id_override(tmp_path: Path, monkeypatch):
    import backend.story_seam_review as mod

    store, chapters = _make_store_with_chapters(
        tmp_path,
        bodies=["第一章结尾独白", "第二章过渡内容", "第三章回扣第一章"],
    )
    ch1, _, ch3 = chapters
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps({"summary": "非相邻章节比对完成。", "findings": []}, ensure_ascii=False),
            "model": "m",
            "provider": "p",
        },
    )
    res = mod.run_seam_review(store, tmp_path, chapter_id=ch3["id"], prev_chapter_id=ch1["id"])
    assert res["prev_chapter_id"] == ch1["id"]
    assert res["prev_chapter_title"] == "第1章"


def test_explicit_error_states_never_fabricate_pass(tmp_path: Path, monkeypatch):
    import backend.story_seam_review as mod

    store, chapters = _make_store_with_chapters(tmp_path)
    ch1, ch2 = chapters

    # Chapter 1 has no predecessor.
    with pytest.raises(mod.SeamReviewError) as exc_info:
        mod.run_seam_review(store, tmp_path, chapter_id=ch1["id"])
    assert exc_info.value.code == "no_predecessor_chapter"
    assert exc_info.value.http_status == 400

    # Self predecessor rejected.
    with pytest.raises(mod.SeamReviewError) as exc_info:
        mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"], prev_chapter_id=ch2["id"])
    assert exc_info.value.http_status == 400

    # Missing explicit predecessor -> 404.
    with pytest.raises(mod.SeamReviewError) as exc_info:
        mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"], prev_chapter_id="nonexistent")
    assert exc_info.value.code == "prev_chapter_not_found"
    assert exc_info.value.http_status == 404

    # Empty chapter body -> 400.
    (tmp_path / ch2["note_path"]).write_text("   \n\n  ", encoding="utf-8")
    with pytest.raises(mod.SeamReviewError) as exc_info:
        mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert exc_info.value.code == "chapter_content_empty"
    assert exc_info.value.http_status == 400

    # Restore body for provider errors.
    (tmp_path / ch2["note_path"]).write_text("# 第二章\n\n林夜推开门。", encoding="utf-8")

    for err_code, status in (("provider_unavailable", 503), ("provider_timeout", 504)):
        def _raise(*a, _code=err_code, _status=status, **kw):
            raise ModelCallError(_code, f"fail {_code}", http_status=_status)

        monkeypatch.setattr(mod, "call_configured_model_text", _raise)
        with pytest.raises(mod.SeamReviewError) as exc_info:
            mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
        assert exc_info.value.code == err_code
        assert exc_info.value.http_status == status

    # Invalid JSON -> 502 explicit error.
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": "not valid json", "model": "m", "provider": "p"},
    )
    with pytest.raises(mod.SeamReviewError) as exc_info:
        mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert exc_info.value.code == "seam_review_invalid_output"
    assert exc_info.value.http_status == 502

    # Unknown rule_id -> 502 explicit error.
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps(
                {
                    "summary": "x",
                    "findings": [{"rule_id": "seam.bogus", "severity": "warning", "message": "bad"}],
                }
            ),
            "model": "m",
            "provider": "p",
        },
    )
    with pytest.raises(mod.SeamReviewError) as exc_info:
        mod.run_seam_review(store, tmp_path, chapter_id=ch2["id"])
    assert exc_info.value.code == "seam_review_invalid_output"
    assert exc_info.value.http_status == 502

    # Never persisted a fake pass audit.
    assert mod.get_latest_seam_review(store, tmp_path, chapter_id=ch2["id"]) is None


def test_project_isolation_and_http_routes(monkeypatch, tmp_path: Path):
    import backend.story_seam_review as mod

    client, _ = _setup_client(monkeypatch, tmp_path, project_id="seam-http")
    client.post("/api/story/projects", json={"project_id": "seam-other", "name": "另一项目"})

    c1 = client.post(
        "/api/story/chapters?project_id=seam-http",
        json={"note_path": "章节/01.md", "title": "第一章", "content": "深夜雨落，林夜握紧银钥。"},
    ).json()
    c2 = client.post(
        "/api/story/chapters?project_id=seam-http",
        json={"note_path": "章节/02.md", "title": "第二章", "content": "林夜低头看着掌心的银钥。"},
    ).json()

    empty_latest = client.get(f"/api/story/chapters/{c2['id']}/seam-review/latest?project_id=seam-http")
    assert empty_latest.status_code == 200
    assert empty_latest.json()["seam_review"] is None

    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps(
                {
                    "summary": "承接顺畅，但情绪略有跳脱。",
                    "findings": [
                        {
                            "rule_id": "seam.emotion_reset",
                            "severity": "info",
                            "message": "章末紧张感在开篇骤然消退。",
                            "prev_quote": "林夜握紧银钥",
                            "curr_quote": "林夜低头看着掌心的银钥",
                            "suggestion": "补充一声呼吸或警觉描写。",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            "model": "m",
            "provider": "p",
        },
    )
    run_res = client.post(f"/api/story/chapters/{c2['id']}/seam-review?project_id=seam-http", json={})
    assert run_res.status_code == 200, run_res.text
    body = run_res.json()
    assert body["project_id"] == "seam-http"
    assert body["prev_chapter_id"] == c1["id"]
    assert len(body["findings"]) == 1

    latest = client.get(f"/api/story/chapters/{c2['id']}/seam-review/latest?project_id=seam-http")
    assert latest.status_code == 200
    assert latest.json()["seam_review"]["audit_id"] == body["audit_id"]

    # Another project cannot see this chapter's seam review.
    other = client.get(f"/api/story/chapters/{c2['id']}/seam-review/latest?project_id=seam-other")
    assert other.status_code == 404

    # Provider error surfaces explicitly as HTTP 503.
    def _unavail(*a, **kw):
        raise ModelCallError("provider_unavailable", "模型未配置", http_status=503)

    monkeypatch.setattr(mod, "call_configured_model_text", _unavail)
    fail_res = client.post(f"/api/story/chapters/{c2['id']}/seam-review?project_id=seam-http", json={})
    assert fail_res.status_code == 503
    assert fail_res.json()["detail"]["code"] == "provider_unavailable"


def test_agent_seam_review_tool_scope_and_no_adopt(tmp_path: Path, monkeypatch):
    import backend.story_seam_review as mod

    store, chapters = _make_store_with_chapters(tmp_path)
    ch1, ch2 = chapters
    registry = build_story_tool_registry()
    names = {tool.name for tool in registry.definitions()}
    assert "run_chapter_seam_review" in names
    assert not any("adopt" in name and "blueprint" in name for name in names)

    ctx_ch2 = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": ch2["id"], "scope": "author"},
    )
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": json.dumps({"summary": "衔接自然。", "findings": []}, ensure_ascii=False),
            "model": "m",
            "provider": "p",
        },
    )
    res = _invoke_tool("run_chapter_seam_review", ctx_ch2, {})
    assert res["status"] == "completed"
    assert res["seam_review"]["prev_chapter_id"] == ch1["id"]

    # Cross-chapter invocation blocked by scope guard.
    with pytest.raises(ToolRejected):
        _invoke_tool("run_chapter_seam_review", ctx_ch2, {"chapter_id": ch1["id"]})

    # Provider failure returns explicit failed status.
    def _fail(*a, **kw):
        raise ModelCallError("provider_unavailable", "不可用", http_status=503)

    monkeypatch.setattr(mod, "call_configured_model_text", _fail)
    fail_res = _invoke_tool("run_chapter_seam_review", ctx_ch2, {})
    assert fail_res["status"] == "failed"
    assert fail_res["error_code"] == "provider_unavailable"
