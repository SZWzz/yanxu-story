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
    body += "\n他放下笔。\n\n他看向窗外。\n\n他站起来。\n"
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
    repetition = next(f for f in audit["findings"] if f["source"].get("rule_id") == "degeneration.repeated_openings")
    assert "连续几段的开头" in repetition["message"] and "他放下笔" in repetition["message"]
    assert "degeneration.repeated_openings" not in repetition["message"]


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

def test_new_punctuation_and_repeated_openings_style_signals():
    from backend.story_style_compiler import scan_style_signals

    mixed = (
        '他说"你好"，又说"再见"。\n'
        "她低头...没有回答。。。只是看着……远处。\n"
        "门开了--风灌进来——他终于回头。\n"
    )
    mixed_scan = scan_style_signals(mixed, max_per_rule=5, max_findings=20)
    by_rule = {item["rule_id"]: item for item in mixed_scan["findings"]}
    assert "punctuation.mixed_quotes_or_ellipsis" in by_rule
    detail = by_rule["punctuation.mixed_quotes_or_ellipsis"]
    assert detail["excerpt"]

    clean = (
        "“你听，”林夜压低声音，“船底又响了。”\n"
        "他停在原地……耳边只有水声——以及另一道更轻的呼吸。\n"
        "「谁在那儿！」\n"
    )
    clean_scan = scan_style_signals(clean, max_per_rule=5, max_findings=20)
    assert "punctuation.mixed_quotes_or_ellipsis" not in {item["rule_id"] for item in clean_scan["findings"]}
    assert "degeneration.repeated_openings" not in {item["rule_id"] for item in clean_scan["findings"]}

    repeated = (
        "他推开门，风雪灌进来。\n\n"
        "他低头看见门槛上的血迹。\n\n"
        "他把手里的灯举高了些。\n\n"
        "他忽然听见身后有人走近。\n"
    )
    repeated_scan = scan_style_signals(repeated, max_per_rule=5, max_findings=20)
    by_rule2 = {item["rule_id"]: item for item in repeated_scan["findings"]}
    assert "degeneration.repeated_openings" in by_rule2
    assert "他" in by_rule2["degeneration.repeated_openings"]["excerpt"]

    # max_per_rule / max_findings protection: still bounded, still info-level (no rewrite).
    bounded = scan_style_signals(repeated * 5, max_per_rule=1, max_findings=3)
    assert len(bounded["findings"]) <= 3
    assert sum(1 for item in bounded["findings"] if item["rule_id"] == "degeneration.repeated_openings") <= 1


def test_character_voice_cards_validation_hash_and_compile_injection():
    from backend.story_blueprint_rules import normalize_chapter_content
    from backend.story_style_compiler import compile_style_rules

    legacy = normalize_book_content({})
    assert "character_voice_cards" not in legacy
    with_empty = normalize_book_content({"character_voice_cards": []})
    assert "character_voice_cards" not in with_empty
    assert blueprint_content_hash(legacy) == blueprint_content_hash(with_empty)

    book = normalize_book_content({
        "character_voice_cards": [
            {
                "entity_id": "ent_a",
                "speech_traits": "话少，常用反问，句尾冷硬。",
                "catchphrases": ["“再说一遍？”"],
                "taboo_phrases": ["“人家”", " “呢喃” "],
            },
            {
                "entity_id": "ent_b",
                "speech_traits": "语速快，爱用比喻和市井俚语。" * 4,
            },
        ],
    })
    cards = book["character_voice_cards"]
    assert len(cards) == 2
    assert cards[0]["taboo_phrases"] == ["“人家”", "“呢喃”"]
    assert len(cards[1]["speech_traits"]) <= 200

    import pytest
    from backend.story_blueprint_rules import BlueprintValidationError

    with pytest.raises(BlueprintValidationError):
        normalize_book_content({"character_voice_cards": [{"entity_id": "ent_a", "speech_traits": "x" * 201}]})
    assert len(cards[1]["speech_traits"]) >= 40
    with pytest.raises(BlueprintValidationError):
        normalize_book_content({
            "character_voice_cards": [
                {"entity_id": f"ent_{i}", "speech_traits": "ok"}
                for i in range(13)
            ]
        })
    with pytest.raises(BlueprintValidationError):
        normalize_book_content({
            "character_voice_cards": [
                {"entity_id": "ent_a", "speech_traits": "ok", "catchphrases": [f"p{i}" for i in range(7)]}
            ]
        })
    with pytest.raises(BlueprintValidationError):
        normalize_book_content({"character_voice_cards": [{"speech_traits": "no entity id"}]})

    chapter = normalize_chapter_content({
        "title": "第二章",
        "participant_entity_ids": ["ent_a"],
    })
    compiled = compile_style_rules(
        book,
        chapter_content=chapter,
        scene_type="confrontation",
        viewer_name="甲",
    )
    assert "ent_a" in compiled["compiled_text"] or "话少，常用反问" in compiled["compiled_text"]
    assert "“再说一遍？”" in compiled["compiled_text"]
    assert "“呢喃”" in compiled["compiled_text"]
    assert "语速快，爱用比喻和市井俚语" not in compiled["compiled_text"]


def test_style_signals_ignore_markdown_rules_and_unrelated_first_char_openings():
    from backend.story_style_compiler import scan_style_signals

    markdown_prose = (
        "第一段——她合上账本。\n\n"
        "---\n\n"
        "| 姓名 | 身份 |\n"
        "| --- | --- |\n"
        "| 林夜 | 捕快 |\n\n"
        "一个声音从门后响起。\n\n"
        "一阵冷风掠过屋檐。\n\n"
        "一夜无话，灯火未熄。\n\n"
        "不知是谁先动了手。\n\n"
        "不过他没有回头。\n\n"
        "不久之后天亮了。\n"
    )
    scan = scan_style_signals(markdown_prose, max_per_rule=5, max_findings=20)
    rule_ids = {item["rule_id"] for item in scan["findings"]}
    assert "punctuation.mixed_quotes_or_ellipsis" not in rule_ids
    assert "degeneration.repeated_openings" not in rule_ids

    # Actual ASCII double dash mixed with Chinese em-dash still triggers.
    real_mixed = "门开了--风灌进来——他回头。"
    assert "punctuation.mixed_quotes_or_ellipsis" in {
        item["rule_id"] for item in scan_style_signals(real_mixed)["findings"]
    }

    # Pronouns (他×3) and identical 2-char names (林夜×3) still trigger.
    by_name = "林夜推开门。\n\n林夜听见脚步。\n\n林夜吹灭油灯。\n"
    assert "degeneration.repeated_openings" in {
        item["rule_id"] for item in scan_style_signals(by_name)["findings"]
    }


def test_style_compiler_renders_entity_names_and_pov_voice_card_and_http_preview(monkeypatch, tmp_path):
    from backend.story_blueprint_rules import normalize_chapter_content
    from backend.story_style_compiler import compile_style_rules

    book = normalize_book_content({
        "character_voice_cards": [
            {"entity_id": "ent_pov", "speech_traits": "克制冷静", "catchphrases": ["且慢"]},
        ],
    })
    chapter = normalize_chapter_content({"title": "第1章", "pov_entity_id": "ent_pov"})
    compiled = compile_style_rules(
        book,
        chapter_content=chapter,
        entity_names={"ent_pov": "沈青"},
    )
    assert "角色 沈青" in compiled["compiled_text"]
    assert "ent_pov" not in compiled["compiled_text"]
    assert "克制冷静" in compiled["compiled_text"]

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    client.post("/api/story/projects", json={"project_id": "style-vc", "name": "StyleVC"}).raise_for_status()
    resp = client.post(
        "/api/story/blueprints/style-preview?project_id=style-vc",
        json={
            "character_voice_cards": [
                {"entity_id": "ent_pov", "speech_traits": "冷峻短句"},
            ],
            "onstage_entity_ids": ["ent_pov"],
        },
    )
    assert resp.status_code == 200, resp.text
    assert "冷峻短句" in resp.json()["compiled_text"]


def test_plugin_blueprint_fields_reject_non_finite_floats():
    import pytest
    from backend.story_blueprint_rules import BlueprintValidationError, _plugin_blueprint_fields

    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(BlueprintValidationError):
            _plugin_blueprint_fields({"demo": {"score": bad}})
