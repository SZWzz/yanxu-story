"""WP-08: 5-channel blind-reader review service, API, agent tool, and persistence."""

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
from backend.story_blind_reader import (
    BLIND_READER_PERSONAS,
    BlindReaderError,
    get_latest_blind_reader,
    run_blind_reader_review,
)
from backend.story_continuity_service import ChapterSettlementService
from backend.story_model_call import ModelCallError
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


BLUEPRINT_SECRET = "BLUEPRINT_SECRET_PURPOSE_9F3"
ENTITY_SECRET = "ENTITY_SECRET_NAME_X7Q"
SETTLEMENT_SECRET = "SETTLEMENT_SECRET_NEW_FACT_K2"
COMMENT_SECRET = "AUTHOR_COMMENT_SECRET_M4"
FUTURE_SECRET = "FUTURE_CHAPTER_SECRET_T8V"
PERSONA_SECRET = "CUSTOM_PERSONA_NOTE_L6"


def _scene(tmp_path: Path):
    notes = tmp_path / "notes"
    notes.mkdir()
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    chapters = []
    positions = []
    bodies = []
    for idx in range(1, 5):
        note_path = f"chapters/{idx:02d}.md"
        target = notes / note_path
        target.parent.mkdir(parents=True, exist_ok=True)
        body = (
            "---\n"
            f"title: 第{idx}章\n"
            "tags: [伏笔]\n"
            "---\n\n"
            f"<!-- {COMMENT_SECRET} -->\n"
            f"# 第{idx}章 标题{idx}\n\n"
            f"第{idx}章正文：“你听，”林夜压低声音，“船底又响了。”\n\n"
            f"他停在原地……耳边只有水声——以及另一道更轻的呼吸。\n\n"
            f"%% 伏笔备注：{COMMENT_SECRET} %%\n"
            f"[作者注: {COMMENT_SECRET}]\n"
        )
        if idx == 4:
            body += f"\n这是后面才写的秘密：{FUTURE_SECRET}。\n"
        target.write_text(body, encoding="utf-8")
        bodies.append(body)
        chapter = store.create_chapter(
            note_path=note_path, title=f"第{idx}章 标题{idx}", status="drafting"
        )
        chapters.append(chapter)
        positions.append(
            store.create_position(label=f"第{idx}幕", chapter_id=chapter["id"], ordinal=idx)
        )
    entity = store.create_entity(kind="character", name=ENTITY_SECRET, summary=ENTITY_SECRET)
    service = store.blueprint_service()
    scope_key = f"chapter:{chapters[0]['id']}"
    current = service.current(scope_key)
    content = dict(current["content"])
    content["purpose"] = BLUEPRINT_SECRET
    content["direction"] = BLUEPRINT_SECRET
    draft = service.save_draft(
        scope_key=scope_key,
        content=content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id="blind-scene-save",
    )
    service.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="blind-scene-adopt",
    )
    ChapterSettlementService(store, notes_root=notes).save_author_settlement(
        chapters[0]["id"],
        {
            "actual_exit_state": {"location": "渡口"},
            "new_facts": [SETTLEMENT_SECRET],
            "resolved_threads": [],
        },
    )
    return store, notes, chapters, positions, entity, bodies


def _valid_output(persona: str = "general_first_reader") -> str:
    return json.dumps(
        {
            "summary": "整体入戏，但有一处提前泄底让读者失去好奇。",
            "persona": persona,
            "channels": {
                "transportation": [
                    {
                        "quote": "船底又响了。",
                        "paragraph_index": 2,
                        "reaction": "被悬念带进场景。",
                        "signal": "positive",
                    },
                    {
                        "quote": "他停在原地……",
                        "paragraph_index": 3,
                        "reaction": "节奏略拖。",
                        "signal": "friction",
                    },
                ],
                "aesthetic": [
                    {
                        "quote": "像有人在外面敲。",
                        "paragraph_index": 4,
                        "reaction": "意象清冷。",
                        "signal": "positive",
                    }
                ],
                "social_simulation": [
                    {
                        "quote": "林夜压低声音",
                        "paragraph_index": 2,
                        "reaction": "人物关系有张力。",
                        "signal": "positive",
                    }
                ],
                "curiosity_prediction": [
                    {
                        "quote": "船底又响了。",
                        "paragraph_index": 2,
                        "reaction": "提前猜出结局。",
                        "signal": "spoiler_risk",
                    },
                    {
                        "quote": "他停在原地……",
                        "paragraph_index": 3,
                        "reaction": "失去兴趣。",
                        "signal": "drop_interest",
                    },
                ],
                "flow": [
                    {
                        "quote": "耳边只有水声",
                        "paragraph_index": 3,
                        "reaction": "读起来顺畅。",
                        "signal": "positive",
                    }
                ],
            },
        },
        ensure_ascii=False,
    )


def _invoke_tool(name: str, context: AgentToolContext, args: dict):
    registry = build_story_tool_registry()
    tool = registry.get(name)
    assert tool is not None, f"tool {name} not registered"
    result = tool.handler(context, tool.args_model(**args))
    return asyncio.run(result) if asyncio.iscoroutine(result) else result


def test_blind_reader_has_required_presets():
    assert set(BLIND_READER_PERSONAS) == {
        "general_first_reader",
        "fanqie_fast_paced",
        "qidian_world_builder",
        "jinjiang_emotion",
        "custom",
    }


def test_run_blind_reader_prompt_is_strictly_reader_only_and_persists_audit(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod

    store, notes, chapters, positions, entity, bodies = _scene(tmp_path)
    captured: dict = {}

    def fake_model(_store, **kwargs):
        captured.update(kwargs)
        return {
            "text": _valid_output("custom"),
            "model": "stub-blind-model",
            "provider": "stub-provider",
        }

    monkeypatch.setattr(mod, "call_configured_model_text", fake_model)
    result = run_blind_reader_review(
        store,
        notes,
        chapter_id=chapters[1]["id"],
        persona="custom",
        custom_persona_note=PERSONA_SECRET,
        window_chapters=2,
    )

    prompt = f"{captured['system_prompt']}\n{captured['user_prompt']}"
    for secret in (
        BLUEPRINT_SECRET,
        ENTITY_SECRET,
        SETTLEMENT_SECRET,
        COMMENT_SECRET,
        FUTURE_SECRET,
    ):
        assert secret not in prompt, f"blind reader prompt leaked {secret}"
    assert "第3章正文" not in prompt
    assert "第2章正文" in prompt
    assert "第1章正文" in prompt
    assert PERSONA_SECRET in prompt
    assert f"{PERSONA_SECRET}（{PERSONA_SECRET}）" not in prompt
    assert "阅读体感" in captured["system_prompt"]
    assert "不要给出" in captured["system_prompt"] and "改稿补丁" in captured["system_prompt"]
    assert set(result["channels"]) == {
        "transportation", "aesthetic", "social_simulation", "curiosity_prediction", "flow",
    }
    assert result["persona"] == "custom"
    assert result["persona_label"]
    assert result["window_chapter_ids"] == [chapters[0]["id"], chapters[1]["id"]]
    assert result["model"] == "stub-blind-model"
    assert result["provider"] == "stub-provider"
    assert result["chapter_revision_id"] == chapters[1]["current_revision_id"]
    assert result["summary"].startswith("整体入戏")
    assert result["freshness"]["state"] == "fresh"

    # Non-positive signals become story_findings with info/warning severity.
    findings = result["findings"]
    assert len(findings) == 3
    severities = {f["rule_id"]: f["severity"] for f in findings}
    assert severities == {
        "reader.transportation.friction": "info",
        "reader.curiosity_prediction.spoiler_risk": "warning",
        "reader.curiosity_prediction.drop_interest": "warning",
    }
    assert all(f["source"]["persona"] == "custom" for f in findings)
    assert all(f["source"]["chapter_revision_id"] == chapters[1]["current_revision_id"] for f in findings)
    by_rule = {f["rule_id"]: f for f in findings}
    assert "阅读卡顿" in by_rule["reader.transportation.friction"]["message"]
    assert by_rule["reader.transportation.friction"]["source"]["signal"] == "friction"
    assert "剧透风险" in by_rule["reader.curiosity_prediction.spoiler_risk"]["message"]
    assert by_rule["reader.curiosity_prediction.spoiler_risk"]["source"]["signal"] == "spoiler_risk"
    assert "弃读风险" in by_rule["reader.curiosity_prediction.drop_interest"]["message"]
    assert by_rule["reader.curiosity_prediction.drop_interest"]["source"]["signal"] == "drop_interest"

    # Persisted in story_audits with manual_report.kind == "blind_reader".
    review = ReviewService(store, notes_root=notes)
    audit = review.get_audit(result["audit_id"])
    assert audit is not None
    manual = audit["report"]["manual_report"]
    assert manual["kind"] == "blind_reader"
    assert manual["persona"] == "custom"
    assert manual["window_chapter_ids"] == [chapters[0]["id"], chapters[1]["id"]]
    assert manual["model"] == "stub-blind-model"
    assert manual["provider"] == "stub-provider"
    assert set(manual["channels"]) == set(result["channels"])
    assert manual["chapter_revision_id"] == chapters[1]["current_revision_id"]

    latest = get_latest_blind_reader(store, notes, chapter_id=chapters[1]["id"])
    assert latest is not None
    assert latest["audit_id"] == result["audit_id"]
    assert latest["freshness"]["state"] == "fresh"

    # Canon, entity and prose remain unchanged; findings can be waived.
    assert store.get_entity(entity["id"])["name"] == ENTITY_SECRET
    assert (notes / chapters[1]["note_path"]).read_text(encoding="utf-8") == bodies[1]
    spoiler = next(f for f in findings if f["rule_id"] == "reader.curiosity_prediction.spoiler_risk")
    waiver = review.waive_finding(spoiler["id"], reason="作者确认此处是有意揭示")
    assert waiver["finding_id"] == spoiler["id"]
    latest_after_waive = get_latest_blind_reader(store, notes, chapter_id=chapters[1]["id"])
    assert latest_after_waive is not None
    waived = next(f for f in latest_after_waive["findings"] if f["id"] == spoiler["id"])
    assert waived["waived"] is True
    assert waived["waivers"][0]["reason"] == "作者确认此处是有意揭示"


def test_blind_reader_uses_manuscript_order_without_story_positions(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader
    from backend.agent_child_scope import ChildMaterialScope, build_scope_fact
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    adapter = ChapterDocumentAdapter(notes, store)
    later = adapter.create(note_path="10.md", content=FUTURE_SECRET)
    current = adapter.create(note_path="2.md", content=f"渡船消失了。<!-- {COMMENT_SECRET} -->")
    first = adapter.create(note_path="1.md", content="天还没有亮。")
    assert not store.list_positions()
    # A child cannot create its own reader grant by guessing a sequence identifier.
    fact = build_scope_fact({"scope": "reader", "reader_position_id": f"sequence:{later['id']}"})
    assert not ChildMaterialScope(store, fact).allowed(first["id"])
    prompts = []

    def review(*args, **kwargs):
        prompts.append(kwargs["user_prompt"])
        return {"text": _valid_output()}

    monkeypatch.setattr(reader, "call_configured_model_text", review)
    report = run_blind_reader_review(store, notes, chapter_id=current["id"])
    assert report["window_chapter_ids"] == [first["id"], current["id"]]
    prompt, = prompts
    assert "天还没有亮" in prompt and "渡船消失了" in prompt
    assert FUTURE_SECRET not in prompt and COMMENT_SECRET not in prompt
    assert not store.list_positions()
    store.update_chapter_note_path(later["id"], "01b.md")
    assert get_latest_blind_reader(store, notes, chapter_id=current["id"])["freshness"]["state"] == "stale"


def test_blind_reader_shares_excerpt_budget_and_reports_actual_coverage(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader

    store, notes, chapters, *_ = _scene(tmp_path)
    bodies = ["开篇" + "风" * 800 + "回望", "短章", "出发" + "雨" * 1200 + "尾声"]
    for chapter, body in zip(chapters, bodies):
        (notes / chapter["note_path"]).write_text(f"<!-- {COMMENT_SECRET} -->\n{body}", encoding="utf-8")
    prompts = []

    def review(*args, **kwargs):
        prompts.append(kwargs["user_prompt"])
        return {"text": _valid_output()}

    monkeypatch.setattr(reader, "call_configured_model_text", review)
    cid = chapters[2]["id"]
    result = run_blind_reader_review(store, notes, chapter_id=cid, window_chapters=3, context_budget_chars=600)
    prompt, = prompts
    assert all(word in prompt for word in ("开篇", "回望", "短章", "出发", "尾声"))
    assert prompt.index("开篇") < prompt.index("短章") < prompt.index("出发")
    assert prompt.count("中段省略") == 2
    assert COMMENT_SECRET not in prompt and FUTURE_SECRET not in prompt
    coverage = result["window_coverage"]
    assert [entry["chapter_id"] for entry in coverage] == [c["id"] for c in chapters[:3]]
    assert [entry["total_chars"] for entry in coverage] == list(map(len, bodies))
    assert [entry["read_chars"] for entry in coverage] == [299, 2, 299]
    assert prompt.count("风") + prompt.count("雨") <= 600 - 10
    latest = get_latest_blind_reader(store, notes, chapter_id=cid)
    assert latest["window_coverage"] == coverage
    assert latest["freshness"]["state"] == "fresh"
    # An external same-size edit in the omitted middle still invalidates the report.
    (notes / chapters[0]["note_path"]).write_text(
        bodies[0][:400] + "雪" + bodies[0][401:], encoding="utf-8",
    )
    assert get_latest_blind_reader(store, notes, chapter_id=cid)["freshness"]["reason"] == "reader_window_changed"


def test_blind_reader_never_substitutes_previous_prose_for_an_empty_target(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader

    store, notes, chapters, *_ = _scene(tmp_path)
    (notes / chapters[1]["note_path"]).write_text("<!-- 作者注 -->\n", encoding="utf-8")
    monkeypatch.setattr(reader, "call_configured_model_text", lambda *a, **kw: pytest.fail("no target prose"))
    with pytest.raises(BlindReaderError) as caught:
        run_blind_reader_review(store, notes, chapter_id=chapters[1]["id"], window_chapters=2)
    assert caught.value.code == "chapter_content_empty"
    assert get_latest_blind_reader(store, notes, chapter_id=chapters[1]["id"]) is None
    monkeypatch.setattr(reader, "call_configured_model_text", lambda *a, **kw: {"text": _valid_output()})
    result = run_blind_reader_review(store, notes, chapter_id=chapters[2]["id"], window_chapters=3)
    assert result["window_chapter_ids"] == [chapters[0]["id"], chapters[2]["id"]]
    assert all(f["source"]["window_chapter_ids"] == result["window_chapter_ids"] for f in result["findings"])


def test_blind_reader_signal_of_wrong_type_is_invalid_output(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader

    store, notes, chapters, *_ = _scene(tmp_path)
    output = json.loads(_valid_output())
    output["channels"]["transportation"][0]["signal"] = ["positive"]
    monkeypatch.setattr(reader, "call_configured_model_text", lambda *a, **kw: {"text": json.dumps(output)})
    with pytest.raises(BlindReaderError) as caught:
        run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"])
    assert caught.value.code == "blind_reader_invalid_output"
    assert get_latest_blind_reader(store, notes, chapter_id=chapters[0]["id"]) is None


def test_blind_reader_invalid_json_returns_502_and_persists_nothing(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod

    store, notes, chapters, *_rest = _scene(tmp_path)
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": "not-valid-json{{{", "model": "m", "provider": "p"},
    )
    with pytest.raises(BlindReaderError) as exc:
        run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"])
    assert exc.value.code == "blind_reader_invalid_output"
    assert exc.value.http_status == 502
    assert ReviewService(store, notes_root=notes).list_audits(chapter_id=chapters[0]["id"]) == []
    assert get_latest_blind_reader(store, notes, chapter_id=chapters[0]["id"]) is None


def test_blind_reader_rejects_output_missing_channels(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod

    store, notes, chapters, *_rest = _scene(tmp_path)
    broken = json.loads(_valid_output())
    del broken["channels"]["flow"]
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": json.dumps(broken, ensure_ascii=False), "model": "m", "provider": "p"},
    )
    with pytest.raises(BlindReaderError) as exc:
        run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"])
    assert exc.value.code == "blind_reader_invalid_output"
    assert exc.value.http_status == 502


def test_blind_reader_provider_unavailable_is_explicit_failure(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod

    store, notes, chapters, *_rest = _scene(tmp_path)

    def unavailable(*a, **kw):
        raise ModelCallError("provider_unavailable", "没有可用模型", 503)

    monkeypatch.setattr(mod, "call_configured_model_text", unavailable)
    with pytest.raises(BlindReaderError) as exc:
        run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"])
    assert exc.value.code == "provider_unavailable"
    assert exc.value.http_status == 503
    assert ReviewService(store, notes_root=notes).list_audits(chapter_id=chapters[0]["id"]) == []


def test_blind_reader_validation_rejects_bad_persona_window_and_custom_note(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod

    store, notes, chapters, *_rest = _scene(tmp_path)
    called = {"n": 0}

    def fake_model(*a, **kw):
        called["n"] += 1
        return {"text": _valid_output(), "model": "m", "provider": "p"}

    monkeypatch.setattr(mod, "call_configured_model_text", fake_model)
    with pytest.raises(BlindReaderError) as exc:
        run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"], persona="unknown")
    assert exc.value.code == "invalid_blind_reader_persona"
    with pytest.raises(BlindReaderError) as exc:
        run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"], persona="custom", custom_persona_note="")
    assert exc.value.code == "invalid_custom_persona_note"
    with pytest.raises(BlindReaderError) as exc:
        run_blind_reader_review(
            store, notes, chapter_id=chapters[0]["id"], persona="custom", custom_persona_note="字" * 301
        )
    assert exc.value.code == "invalid_custom_persona_note"
    for bad_window in (0, 6, "3", True):
        with pytest.raises(BlindReaderError) as exc:
            run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"], window_chapters=bad_window)
        assert exc.value.code == "invalid_window_chapters"
    assert called["n"] == 0


def test_chapter_three_reports_and_digest_track_the_same_chapter_two_prose(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader, story_seam_review as seam
    from backend.http.routers import story_workflows as workflows

    store, notes, chapters, *_ = _scene(tmp_path)
    previous, chapter = chapters[1:3]
    monkeypatch.setattr(workflows, "get_project_context", lambda _: type("Context", (), {"story_store": store})())
    monkeypatch.setattr(workflows, "get_project_notes_dir", lambda *a, **kw: notes)
    monkeypatch.setattr(reader, "call_configured_model_text", lambda *a, **kw: {"text": _valid_output()})
    issue = {"rule_id": "seam.time_jump", "severity": "warning", "message": "核对过渡"}
    monkeypatch.setattr(seam, "call_configured_model_text", lambda *a, **kw: {"text": json.dumps({"findings": [issue]})})
    third = chapter["id"]
    checked = seam.run_seam_review(store, notes, chapter_id=third, prev_chapter_id=previous["id"])
    # An older one-chapter report remains fresh even after chapter two changes.
    # It must not silently replace the newest, now out-of-date two-chapter report.
    run_blind_reader_review(store, notes, chapter_id=third, window_chapters=1)
    blind = run_blind_reader_review(store, notes, chapter_id=third, window_chapters=2)
    assert blind["window_chapter_ids"] == [previous["id"], third]
    before = workflows._build_observation_digest("alpha")["unwaived_observation_counts"]
    assert before["seam"] and before["blind_reader"]
    (notes / chapters[0]["note_path"]).write_text("第一章不在盲读范围。", encoding="utf-8")
    assert get_latest_blind_reader(store, notes, chapter_id=third)["freshness"]["state"] == "fresh"
    (notes / previous["note_path"]).write_text("第二章末改成握玉。", encoding="utf-8")
    latest = get_latest_blind_reader(store, notes, chapter_id=third)
    assert latest["freshness"] == {"state": "stale", "reason": "reader_window_changed"}
    assert latest["window_chapters"] == 2
    review = ReviewService(store, notes_root=notes)
    for audit_id in (checked["audit_id"], blind["audit_id"]):
        assert review.get_audit(audit_id)["freshness"]["state"] == "stale"
        assert review.list_findings(audit_id=audit_id)[0]["freshness"]["state"] == "stale"
    assert workflows._build_observation_digest("alpha")["unwaived_observation_count"] == 0
    run_blind_reader_review(store, notes, chapter_id=third, window_chapters=2)
    assert get_latest_blind_reader(store, notes, chapter_id=third)["freshness"]["state"] == "fresh"
    assert workflows._build_observation_digest("alpha")["unwaived_observation_counts"]["blind_reader"]


def test_blind_reader_rejects_a_previous_chapter_edit_during_generation(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader

    store, notes, chapters, *_ = _scene(tmp_path)
    def edit(*args, **kwargs):
        (notes / chapters[1]["note_path"]).write_text("握住玉佩。", encoding="utf-8")
        return {"text": _valid_output()}
    monkeypatch.setattr(reader, "call_configured_model_text", edit)
    with pytest.raises(BlindReaderError) as error:
        run_blind_reader_review(store, notes, chapter_id=chapters[2]["id"], window_chapters=2)
    assert error.value.code == "reader_window_changed"
    assert not get_latest_blind_reader(store, notes, chapter_id=chapters[2]["id"])


def test_blind_reader_failed_finding_does_not_replace_the_last_report(tmp_path, monkeypatch):
    from backend import story_blind_reader as reader
    from backend.http.routers import story_workflows as workflows

    store, notes, chapters, *_ = _scene(tmp_path)
    monkeypatch.setattr(reader, "call_configured_model_text", lambda *a, **kw: {"text": _valid_output()})
    chapter_id = chapters[2]["id"]
    first = run_blind_reader_review(store, notes, chapter_id=chapter_id)

    def fail(*args, **kwargs):
        raise RuntimeError("finding failed")

    monkeypatch.setattr(ReviewService, "add_finding", fail)
    with pytest.raises(RuntimeError, match="finding failed"):
        run_blind_reader_review(store, notes, chapter_id=chapter_id)
    assert get_latest_blind_reader(store, notes, chapter_id=chapter_id)["audit_id"] == first["audit_id"]
    with store._connect() as conn:
        conn.executemany(
            """INSERT INTO story_audits
               SELECT ?, project_id, chapter_id, chapter_revision_id, input_fingerprint,
                      rule_version, status, '{}', '2099-01-01', updated_at
               FROM story_audits WHERE id=?""",
            [(f"unrelated-{index}", first["audit_id"]) for index in range(201)],
        )
    assert get_latest_blind_reader(store, notes, chapter_id=chapter_id)["audit_id"] == first["audit_id"]
    monkeypatch.setattr(workflows, "get_project_context", lambda _: type("Context", (), {"story_store": store})())
    monkeypatch.setattr(workflows, "get_project_notes_dir", lambda *a, **kw: notes)
    assert workflows._build_observation_digest("alpha")["unwaived_observation_counts"]["blind_reader"]


def test_blind_reader_freshness_marks_stale_after_chapter_revision_changes(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod
    from backend.story_documents import ChapterDocumentAdapter

    store, notes, chapters, *_rest = _scene(tmp_path)
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": _valid_output(), "model": "m", "provider": "p"},
    )
    result = run_blind_reader_review(store, notes, chapter_id=chapters[0]["id"], window_chapters=1)
    assert result["freshness"]["state"] == "fresh"

    ChapterDocumentAdapter(notes, store).update(
        chapters[0]["id"],
        expected_revision_id=chapters[0]["current_revision_id"],
        content="# 第1章 标题1\n\n作者改后的新正文。\n",
        content_supplied=True,
        author="author",
    )
    latest = get_latest_blind_reader(store, notes, chapter_id=chapters[0]["id"])
    assert latest is not None
    assert latest["freshness"]["state"] == "stale"
    assert latest["freshness"]["reason"] == "chapter_revision_changed"


def _setup_client(monkeypatch, tmp_path: Path, project_id: str = "blind-http"):
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": project_id, "name": "盲读测试"})
    assert res.status_code in (200, 201), res.text
    return client, vault


def test_http_blind_reader_routes_and_project_isolation(monkeypatch, tmp_path):
    import backend.story_blind_reader as mod

    client, _vault = _setup_client(monkeypatch, tmp_path)
    other = client.post("/api/story/projects", json={"project_id": "blind-other", "name": "另一个项目"})
    assert other.status_code in (200, 201), other.text
    chapter = client.post(
        "/api/story/chapters?project_id=blind-http",
        json={"note_path": "chapters/01.md", "title": "第一章", "content": "船底又响了。\n\n他停在原地……"},
    ).json()
    position = client.post(
        "/api/story/positions?project_id=blind-http",
        json={"label": "第1幕", "chapter_id": chapter["id"], "ordinal": 1},
    ).json()

    openapi = main.app.openapi()["paths"]
    assert "/api/story/chapters/{chapter_id}/blind-reader" in openapi
    assert "post" in openapi["/api/story/chapters/{chapter_id}/blind-reader"]
    assert "/api/story/chapters/{chapter_id}/blind-reader/latest" in openapi

    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {
            "text": _valid_output("jinjiang_emotion"),
            "model": "stub-model",
            "provider": "stub-provider",
        },
    )
    ran = client.post(
        f"/api/story/chapters/{chapter['id']}/blind-reader?project_id=blind-http",
        json={
            "persona": "jinjiang_emotion",
            "window_chapters": 1,
        },
    )
    assert ran.status_code == 200, ran.text
    body = ran.json()
    assert body["persona"] == "jinjiang_emotion"
    assert set(body["channels"]) == {
        "transportation", "aesthetic", "social_simulation", "curiosity_prediction", "flow",
    }
    assert body["window_chapter_ids"] == [chapter["id"]]
    assert position["id"]

    latest = client.get(
        f"/api/story/chapters/{chapter['id']}/blind-reader/latest?project_id=blind-http"
    )
    assert latest.status_code == 200, latest.text
    assert latest.json()["blind_reader"]["audit_id"] == body["audit_id"]

    # Cross-project isolation: the other project cannot read or run this chapter.
    denied_latest = client.get(
        f"/api/story/chapters/{chapter['id']}/blind-reader/latest?project_id=blind-other"
    )
    assert denied_latest.status_code in (404, 400)
    denied_run = client.post(
        f"/api/story/chapters/{chapter['id']}/blind-reader?project_id=blind-other",
        json={"persona": "general_first_reader"},
    )
    assert denied_run.status_code in (404, 400)

    # Invalid model output -> HTTP 502 with explicit code.
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": "not-json", "model": "m", "provider": "p"},
    )
    invalid = client.post(
        f"/api/story/chapters/{chapter['id']}/blind-reader?project_id=blind-http",
        json={"persona": "general_first_reader"},
    )
    assert invalid.status_code == 502
    assert invalid.json()["detail"]["code"] == "blind_reader_invalid_output"

    # Provider unavailable -> HTTP 503 with explicit code.
    def unavailable(*a, **kw):
        raise ModelCallError("provider_unavailable", "未配置模型", 503)

    monkeypatch.setattr(mod, "call_configured_model_text", unavailable)
    failed = client.post(
        f"/api/story/chapters/{chapter['id']}/blind-reader?project_id=blind-http",
        json={"persona": "general_first_reader"},
    )
    assert failed.status_code == 503
    assert failed.json()["detail"]["code"] == "provider_unavailable"


def test_agent_blind_reader_tool_is_readonly_scoped_and_explicit_on_failure(tmp_path, monkeypatch):
    import backend.story_blind_reader as mod

    store, notes, chapters, *_rest = _scene(tmp_path)
    registry = build_story_tool_registry()
    tool = registry.get("run_blind_reader_review")
    assert tool is not None
    assert tool.side_effects == ("audit_write",)
    assert tool.access == "propose"
    assert tool.requires_approval is False

    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=notes,
        context_snapshot={"chapter_id": chapters[1]["id"], "scope": "author"},
    )
    monkeypatch.setattr(
        mod,
        "call_configured_model_text",
        lambda *a, **kw: {"text": _valid_output("fanqie_fast_paced"), "model": "m", "provider": "p"},
    )
    res = _invoke_tool("run_blind_reader_review", ctx, {"persona": "fanqie_fast_paced", "window_chapters": 2})
    assert res["status"] == "completed"
    assert res["blind_reader"]["persona"] == "fanqie_fast_paced"
    assert res["blind_reader"]["window_chapter_ids"] == [chapters[0]["id"], chapters[1]["id"]]
    assert res["project_id"] == "alpha"

    # Chapter boundary enforced just like settlement/seam tools.
    with pytest.raises(ToolRejected):
        _invoke_tool("run_blind_reader_review", ctx, {"chapter_id": chapters[0]["id"]})

    def unavailable(*a, **kw):
        raise ModelCallError("provider_unavailable", "不可用", 503)

    monkeypatch.setattr(mod, "call_configured_model_text", unavailable)
    failed = _invoke_tool("run_blind_reader_review", ctx, {"persona": "general_first_reader"})
    assert failed["status"] == "failed"
    assert failed["error_code"] == "provider_unavailable"
