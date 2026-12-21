from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from backend.agent_harness import instructions_for
from backend.agent_tools import AgentToolContext
from backend.story_blueprint_rules import (
    blueprint_content_hash,
    empty_book_content,
    normalize_book_content,
)
from backend.story_review import ReviewService, content_fingerprint
from backend.story_state import StoryStateStore
from backend.story_style_compiler import compile_style_rules, infer_scene_type_from_text


def test_normalize_book_content_preserves_legacy_hash_and_accepts_style_profile():
    legacy = empty_book_content()
    assert "style_profile" not in legacy
    assert blueprint_content_hash(normalize_book_content({})) == blueprint_content_hash(legacy)

    configured = normalize_book_content({
        "style_requirements": "冷峻克制",
        "style_profile": {
            "pov_distance": "close_third",
            "sentence_rhythm": "action_short",
            "default_scene_type": "confrontation",
            "anti_ai_strictness": "strict",
            "dialogue_ratio_hint": "40~55%",
            "custom_banned_phrases": [" 令人震惊的是 ", "令人震惊的是", "空气凝固"],
        },
    })
    profile = configured["style_profile"]
    assert profile["pov_distance"] == "close_third"
    assert profile["anti_ai_strictness"] == "strict"
    assert profile["custom_banned_phrases"] == ["令人震惊的是", "空气凝固"]


def test_compile_style_rules_targets_single_scene_and_stays_compact():
    book = normalize_book_content({
        "style_requirements": "白描见骨",
        "style_profile": {
            "pov_distance": "close_third",
            "sentence_rhythm": "action_short",
            "anti_ai_strictness": "strict",
            "custom_banned_phrases": ["莫名的恐惧"],
        },
    })

    confrontation = compile_style_rules(
        book,
        scene_type="confrontation",
        viewer_name="沈青",
        forbidden_proper_nouns=["天机阁", "顾长安"],
    )
    action = compile_style_rules(book, scene_type="action")

    assert confrontation["scene_type"] == "confrontation"
    assert "对峙" in confrontation["compiled_text"]
    assert "一招换一口气" not in confrontation["compiled_text"]
    assert "沈青" in confrontation["compiled_text"]
    assert "天机阁" in confrontation["compiled_text"]
    assert "莫名的恐惧" in confrontation["active_banned_phrases"]
    assert confrontation["estimated_tokens"] <= 280

    assert action["scene_type"] == "action"
    assert "短句" in action["compiled_text"]
    assert infer_scene_type_from_text("把第8章渡口突围打斗改得干脆些") == "action"


def test_style_compiler_hooks_into_agent_instructions_review_and_http_preview(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    store = StoryStateStore(tmp_path, project_id="default")
    client = TestClient(main.app)

    preview = client.post(
        "/api/story/blueprints/style-preview",
        json={
            "style_profile": {
                "pov_distance": "close_third",
                "sentence_rhythm": "action_short",
                "anti_ai_strictness": "strict",
            },
            "scene_type": "confrontation",
            "viewer_name": "沈青",
        },
    )
    assert preview.status_code == 200
    preview_data = preview.json()
    assert preview_data["scene_type"] == "confrontation"
    assert preview_data["estimated_tokens"] > 0
    assert "compiled-style-rules" in preview_data["compiled_text"]

    # Instructions hook injects compiled style rules without full skill dump
    ctx = AgentToolContext(
        project_id="default",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=Path(tmp_path),
        context_snapshot={
            "workflow": "continue_chapter",
            "compiled_style_rules": preview_data,
        },
    )
    instructions = instructions_for(ctx)
    assert "<compiled-style-rules" in instructions
    assert "贴身" in instructions or "POV" in instructions

    # Review hook scans anti-AI clichés configured in adopted book blueprint
    book_service = store.blueprint_service()
    draft = book_service.save_draft(
        scope_key="book",
        content={
            **empty_book_content(),
            "style_profile": {
                "pov_distance": "close_third",
                "sentence_rhythm": "action_short",
                "anti_ai_strictness": "strict",
                "custom_banned_phrases": ["令人意想不到"],
            },
        },
        base_content_hash=book_service.current("book")["content_hash"],
        base_adopted_revision_id=book_service.current("book")["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_style_draft",
    )
    book_current = book_service.current("book")
    book_service.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=book_current["content_hash"],
        expected_adopted_revision_id=book_current["adopted_revision_id"],
        operation_id="op_style_adopt",
    )

    (tmp_path / "chapters").mkdir(parents=True, exist_ok=True)
    body = "# 第1章\n\n第一段正常。\n\n空气仿佛凝固了，沈青不禁心头一震，这结果令人意想不到。\n"
    (tmp_path / "chapters" / "ch01.md").write_text(body, encoding="utf-8")
    ch = store.create_chapter(note_path="chapters/ch01.md", title="第1章", status="drafting")
    ch = store.update_chapter(
        ch["id"],
        content_hash=content_fingerprint(body),
        content_length=len(body),
        content=body,
    )
    audit = ReviewService(store, notes_root=tmp_path).create_audit(
        chapter_id=ch["id"],
        chapter_revision_id=ch["current_revision_id"],
        run_rules=True,
    )
    style_findings = [f for f in audit["findings"] if f["rule_id"] == "style.anti_ai_phrase"]
    assert style_findings
    matched_text = " ".join(f["message"] for f in style_findings)
    assert "令人意想不到" in matched_text or "不禁" in matched_text
