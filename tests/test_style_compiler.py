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


def test_deep_style_compiler_signals_redaction_and_sample_analysis(tmp_path):
    from backend.story_blueprint_rules import normalize_chapter_content
    from backend.story_style_compiler import (
        analyze_style_sample,
        check_prose_style,
        infer_scene_type_for_chapter,
        scan_style_signals,
    )

    book = normalize_book_content({
        "style_requirements": "白描克制",
        "style_profile": {
            "pov_distance": "close_third",
            "sentence_rhythm": "action_short",
            "default_scene_type": "auto",
            "anti_ai_strictness": "strict",
            "dialogue_ratio_hint": "35~55%",
            "custom_banned_phrases": [f"禁词{i:02d}" for i in range(1, 16)],
            "voice_exemplars": ["顾长安抬手按住剑柄，茶盏里的水纹微微晃了晃。"],
            "contrast_pairs": [
                {"ai_pattern": "他心中五味杂陈", "preferred": "他盯着茶杯沿上的豁口，没说话", "note": "动作代心理"}
            ],
        },
        "reference_isolation": {
            "template_name": "参考模板",
            "forbidden_proper_nouns": ["顾长安"],
            "local_replacement_hints": {"顾长安": "沈清"},
        },
    })
    assert book["style_profile"]["voice_exemplars"] == ["顾长安抬手按住剑柄，茶盏里的水纹微微晃了晃。"]
    assert len(book["style_profile"]["contrast_pairs"]) == 1

    chapter = normalize_chapter_content({
        "title": "第二章",
        "scene_beats": [
            {"id": "b1", "title": "堂前对峙", "beat_kind": "conflict", "subtext": "试探口风", "hook_label": ""}
        ],
        "style_override": {
            "sentence_rhythm": "dialogue_driven",
            "dialogue_ratio_hint": "50~70%",
            "override_note": "本场对话密集，收紧旁白",
        },
    })
    inferred = infer_scene_type_for_chapter("继续写这一段", chapter_content=chapter, default_scene="general")
    assert inferred == "confrontation"

    compiled = compile_style_rules(book, chapter_content=chapter, scene_type="auto", viewer_name="沈清")
    # All 15 banned phrases should be tracked and compiled without slicing at [:10].
    assert "禁词15" in compiled["compiled_text"]
    assert len(compiled["active_banned_phrases"]) >= 15
    # Reference proper noun inside voice exemplar must be redacted before reaching generation.
    assert "顾长安" not in compiled["compiled_text"].split("[禁忌]")[0]
    assert "[参考专名]" in compiled["compiled_text"]
    assert "避免：他心中五味杂陈 -> 改用：他盯着茶杯沿上的豁口，没说话" in compiled["compiled_text"]
    assert "dialogue_driven" in compiled["rule_subset_labels"]

    noisy_prose = (
        "值得注意的是，夜色深沉。值得注意的是，风声在窗外停顿了。"
        "似乎仿佛隐隐有一种难以言喻的压力落在肩头，他微微轻轻缓缓不禁抬眼望去，看着门外那把生锈的钥匙，看着台阶上的青苔，看着熄灭的灯笼，看着墙角湿漉漉的砖缝，也看着檐角滴落的冷雨。"
        "顾长安站在廊下。"
    )
    sig = scan_style_signals(noisy_prose)
    rule_ids = {item["rule_id"] for item in sig["findings"]}
    assert "template.transition" in rule_ids
    assert "surface.repeated-softeners" in rule_ids
    assert "surface.action-adverb-stack" in rule_ids
    assert "rhythm.comma-density" in rule_ids

    checked = check_prose_style(
        noisy_prose,
        book_content=book,
        chapter_content=chapter,
        protected_terms=["沈清"],
    )
    assert checked["metrics"]["dialogue_ratio"] == 0.0
    assert checked["anti_ai_hits"]
    assert checked["reference_noun_leaks"]
    assert any("对话" in note for note in checked["alignment_notes"])

    sample = (
        "「钥匙在哪？」沈清问。\n"
        "「在灯座底下。」对方压低声音。\n"
        "沈清伸手一探。摸到了冷硬的铜边。他抽回手，转身就走。"
    )
    analyzed = analyze_style_sample(sample)
    assert 0.25 < analyzed["metrics"]["dialogue_ratio"] < 0.35
    assert analyzed["suggested_style_profile"]["sentence_rhythm"] in {"action_short", "dialogue_driven", "balanced"}
    assert analyzed["exemplar_excerpt"]
