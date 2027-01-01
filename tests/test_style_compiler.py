import asyncio
from pathlib import Path

import pytest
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


def test_pov_has_priority_over_storage_order_and_explicit_empty_scope_is_final():
    cards = [{"entity_id": f"c{i}", "speech_traits": f"语气{i}"} for i in range(8)]
    chapter = {"pov_entity_id": "c6", "participant_entity_ids": ["c6", "no-card", *[f"c{i}" for i in range(6)]],
               "mentioned_entity_ids": ["c7"]}
    legacy = compile_style_rules({"character_voice_cards": cards}, chapter_content=chapter)
    assert legacy["voice_card_count"] == 0
    result = compile_style_rules({}, voice_cards=cards, chapter_content=chapter)
    text = result["compiled_text"]
    assert "语气6" in text and text.index("语气6") < text.index("语气0")
    assert "语气5" not in text and "语气7" not in text
    assert result["voice_card_count"] == 6
    filtered = compile_style_rules({}, voice_cards=cards, chapter_content=chapter, onstage_entity_ids=[])
    assert "语气" not in filtered["compiled_text"] and filtered["voice_card_count"] == 0


def test_voice_card_budget_counts_header_separators_and_truncation_marks():
    from backend.context_builder import estimate_context_tokens

    cards = [{"entity_id": f"c{i}", "speech_traits": "慢" * 200, "dialogue_example": "行" * 300,
              "catchphrases": [f"{x}" + "唉" * 79 for x in range(6)],
              "taboo_phrases": [f"{x}" + "呀" * 79 for x in range(6)]} for i in range(8)]
    result = compile_style_rules(
        {}, voice_cards=cards, onstage_entity_ids=[card["entity_id"] for card in cards],
    )
    block = result["compiled_text"].splitlines()[-2]
    assert block.startswith("[角色声音卡]") and "…" in block
    assert estimate_context_tokens(block) <= 900
    assert result["voice_card_count"] == block.count("角色 c") == 6


def _start_chapter(tmp_path):
    from tests.test_agent_blueprint_tools import _env

    store, service, chapter, path = _env(tmp_path)
    pov = store.create_entity(kind="character", name="小满")
    second = store.create_entity(kind="character", name="隔壁邻居")
    chapter = store.update_chapter(
        chapter["id"], pov_entity_id=pov["id"], participant_entity_ids=[second["id"]],
    )
    return store, service, chapter["id"], pov, second, path


def _instructions(store, chapter_id, **context):
    from backend.agent_service_instructions import chapter_instructions
    from backend.agent_store import AgentStore

    turn = {"chapter_id": chapter_id, "prompt": "接着写钟楼这一场"}
    return chapter_instructions(AgentStore(store), turn, {
        "scope": "author", "workflow": "continue_chapter", "chapter_id": chapter_id, **context,
    }, {})[1]


def _save_profile(store, character, **fields):
    return store.update_character_profile(
        character["id"], fields, expected_revision_id=character["revision_id"],
    )


def test_chapter_uses_live_profile_and_freezes_on_resume_without_adopting_book(tmp_path):
    from backend.story_branch_sandbox import build_branch_context_manifest

    store, service, chapter_id, pov, _, _ = _start_chapter(tmp_path)
    before = service.current("book")
    estimate = build_branch_context_manifest(store, chapter_id=chapter_id)["style_estimated_tokens"]
    committed = _save_profile(
        store, pov, dialogue_example="吃了没？", personality="PRIVATE-PERSONALITY", background="PRIVATE-PAST",
    )
    live = _instructions(store, chapter_id)
    assert "典型对白：吃了没？" in live["compiled_style_rules"]["compiled_text"]
    assert "PRIVATE-" not in str(live)
    assert build_branch_context_manifest(store, chapter_id=chapter_id)["style_estimated_tokens"] > estimate
    assert "吃了没" not in str(_instructions(store, chapter_id, _book_settings={
        "version": 1, "mode": "selected", "sections": ["themes"], "character_ids": [],
    }))
    _save_profile(store, {**pov, "revision_id": committed["revision_id"]})
    assert "吃了没" not in str(_instructions(store, chapter_id))
    assert "吃了没" in str(_instructions(
        store, chapter_id, _frozen_instruction_prompts=live["_frozen_instruction_prompts"],
    ))
    assert service.current("book") == before


def test_reference_only_triggers_chapter_instructions_and_resume_keeps_frozen_text(tmp_path):
    from tests.test_agent_blueprint_tools import _adopt_initial

    store, service, chapter_id, _, _, path = _start_chapter(tmp_path)
    original = path.read_bytes()
    before = _instructions(store, chapter_id)
    _adopt_initial(service, "book", {"reference_isolation": {"forbidden_proper_nouns": ["天机阁"]}})
    fresh = _instructions(store, chapter_id)
    assert "严禁混入参考专名: 天机阁" in fresh["compiled_style_rules"]["compiled_text"]
    resumed = _instructions(store, chapter_id, _frozen_instruction_prompts=before["_frozen_instruction_prompts"])
    assert resumed == before
    assert path.read_bytes() == original


def test_frozen_style_and_scene_hints_do_not_require_live_chapter_resolution(tmp_path, monkeypatch):
    from tests.test_agent_blueprint_tools import _adopt_initial

    store, service, chapter_id, _, _, _ = _start_chapter(tmp_path)
    _adopt_initial(service, "book", {"style_requirements": "少解释，多动作"})
    fields = _instructions(store, chapter_id, scope="pov")

    def unexpected_lookup(*_args, **_kwargs):
        pytest.fail("a frozen checkpoint must not resolve live POV, names, or voices")

    monkeypatch.setattr(store, "get_chapter", unexpected_lookup)
    resumed = _instructions(store, chapter_id, scope="pov",
                            _frozen_instruction_prompts=fields["_frozen_instruction_prompts"])
    assert resumed["compiled_style_rules"]["compiled_text"] == fields["compiled_style_rules"]["compiled_text"]


@pytest.mark.parametrize("gate", ["hidden", "archived", "pov_disclosure", "reader_disclosure"])
def test_real_chapter_scope_filters_voice_text_and_names_in_prompt_and_tool(tmp_path, gate):
    from backend.agent_tool_schemas import CheckProseStyleArgs, CompileSceneStyleArgs
    from backend.agent_tool_style import _check_prose_style, _compile_scene_style
    from tests.test_agent_blueprint_tools import _scoped_context

    store, service, chapter_id, pov, second, _ = _start_chapter(tmp_path)
    saved = _save_profile(store, second, speech_traits="SECRET-VOCAL", dialogue_example="SECRET-LINE")
    _save_profile(store, pov, speech_traits="问候代替道谢")
    context = {"scope": "author"}
    if gate == "hidden":
        with store._connect() as db:
            db.execute(
                "INSERT INTO story_material_bindings(project_id,entity_id,type_id,created_at) VALUES(?,?,?,?)",
                (store.project_id, second["id"], "custom", "now"),
            )
    elif gate == "archived":
        store.update_entity(second["id"], expected_revision_id=saved["revision_id"], status="archived")
    else:
        early = store.create_position(label="第一章", ordinal=10)
        late = store.create_position(label="第二章", ordinal=20)
        store.record_disclosure(record_type="entity", record_id=second["id"], position_id=late["id"])
        context = {"scope": gate.split("_")[0], "reader_position_id": early["id"]}
    fields = _instructions(store, chapter_id, **context)
    ctx = _scoped_context(store, chapter_id=chapter_id)
    ctx.context_snapshot.update(context)
    compiled = asyncio.run(_compile_scene_style(ctx, CompileSceneStyleArgs(chapter_id=chapter_id)))
    checked = asyncio.run(_check_prose_style(ctx, CheckProseStyleArgs(chapter_id=chapter_id, content="钟响了。")))
    assert "隔壁邻居" not in checked["protected_terms"]
    assert "小满" in checked["protected_terms"]
    for result in (fields["compiled_style_rules"], compiled):
        assert "SECRET-VOCAL" not in result["compiled_text"]
        assert "SECRET-LINE" not in result["compiled_text"]
        assert "隔壁邻居" not in result["compiled_text"]
        assert "角色 小满" in result["compiled_text"]
        assert "问候代替道谢" in result["compiled_text"]
        assert result["voice_card_count"] == 1


def test_hidden_pov_name_and_voice_never_enter_scene_guidance_or_branch_estimate(tmp_path):
    from backend.agent_tool_schemas import CompileSceneStyleArgs
    from backend.agent_tool_style import _compile_scene_style
    from backend.story_branch_sandbox import build_branch_context_manifest
    from tests.test_agent_blueprint_tools import _scoped_context

    store, service, chapter_id, pov, _, _ = _start_chapter(tmp_path)
    with store._connect() as db:
        db.execute(
            "INSERT INTO story_material_bindings(project_id,entity_id,type_id,created_at) VALUES(?,?,?,?)",
            (store.project_id, pov["id"], "custom", "now"),
        )
    before = build_branch_context_manifest(store, chapter_id=chapter_id)
    _save_profile(store, pov, speech_traits="SECRET-VOCAL")
    fields = _instructions(store, chapter_id, scope="pov", viewer_entity_id=pov["id"])
    compiled = asyncio.run(_compile_scene_style(
        _scoped_context(store, chapter_id=chapter_id), CompileSceneStyleArgs(chapter_id=chapter_id),
    ))
    for text in (fields["_frozen_instruction_prompts"]["compiled_style_text"], compiled["compiled_text"]):
        assert "SECRET-VOCAL" not in text and "小满" not in text
    assert build_branch_context_manifest(store, chapter_id=chapter_id)["style_estimated_tokens"] == (
        before["style_estimated_tokens"]
    )


def test_selected_book_turn_cannot_stage_independent_style_or_read_private_samples(tmp_path):
    from backend.agent_tool_outcomes import ToolRejected
    from backend.agent_tool_schemas import StageStyleProfileArgs
    from backend.agent_tool_style import _stage_style_profile
    from tests.test_agent_blueprint_tools import _adopt_initial, _scoped_context

    store, service, _, _, _, _ = _start_chapter(tmp_path)
    _adopt_initial(service, "book", {
        "style_profile": {"voice_exemplars": ["PRIVATE-SAMPLE"]},
        "reference_isolation": {"forbidden_proper_nouns": ["PRIVATE-REFERENCE"]},
    })
    ctx = _scoped_context(store)
    with pytest.raises(ToolRejected, match="blueprint_conflict"):
        asyncio.run(_stage_style_profile(ctx, StageStyleProfileArgs(style_requirements="短句", expected_current_hash="old")))
    ctx.context_snapshot["_book_settings"] = {"version": 1, "mode": "selected", "sections": ["themes"],
                                               "character_ids": []}
    with pytest.raises(ToolRejected):
        asyncio.run(_stage_style_profile(ctx, StageStyleProfileArgs(style_requirements="短句")))
    fields = _instructions(store, None, workflow="", **ctx.context_snapshot)
    assert "PRIVATE-" not in str(fields)
    assert service.pending_proposals()["count"] == 0


@pytest.mark.parametrize("scope", ["pov", "reader"])
def test_later_chapter_cannot_supply_voice_guidance_before_disclosure(tmp_path, scope):
    from backend.agent_tool_schemas import CompileSceneStyleArgs
    from backend.agent_tool_style import _compile_scene_style
    from tests.test_agent_blueprint_tools import _scoped_context

    store, service, chapter_id, pov, _, _ = _start_chapter(tmp_path)
    early = store.create_position(label="第一章", ordinal=10)
    late = store.create_position(label="第二章", ordinal=20)
    store.record_disclosure(record_type="chapter", record_id=chapter_id, position_id=late["id"])
    _save_profile(store, pov, speech_traits="FUTURE-SCENE")
    ctx = _scoped_context(store, chapter_id=chapter_id, scope=scope)
    for horizon, allowed in ((early["id"], False), (late["id"], True)):
        ctx.context_snapshot["reader_position_id"] = horizon
        fields = _instructions(store, chapter_id, scope=scope, reader_position_id=horizon)
        compiled = asyncio.run(_compile_scene_style(ctx, CompileSceneStyleArgs(chapter_id=chapter_id)))
        assert ("FUTURE-SCENE" in str(fields)) == allowed
        assert ("FUTURE-SCENE" in str(compiled)) == allowed
        if not allowed:
            assert "小满" not in str(fields)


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


def test_legacy_character_voice_card_normalization_and_explicit_profile_compilation():
    from backend.story_blueprint_rules import (
        BlueprintValidationError, normalize_chapter_content, normalize_character_voice_cards,
    )

    assert normalize_character_voice_cards([]) == []
    cards = normalize_character_voice_cards([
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
    ])
    assert len(cards) == 2
    assert cards[0]["taboo_phrases"] == ["“人家”", "“呢喃”"]
    assert len(cards[1]["speech_traits"]) <= 200

    with pytest.raises(BlueprintValidationError):
        normalize_character_voice_cards([{"entity_id": "ent_a", "speech_traits": "x" * 201}])
    assert len(cards[1]["speech_traits"]) >= 40
    with pytest.raises(BlueprintValidationError):
        normalize_character_voice_cards([{"entity_id": f"ent_{i}", "speech_traits": "ok"} for i in range(13)])
    with pytest.raises(BlueprintValidationError):
        normalize_character_voice_cards([
            {"entity_id": "ent_a", "speech_traits": "ok", "catchphrases": [f"p{i}" for i in range(7)]}
        ])
    with pytest.raises(BlueprintValidationError):
        normalize_character_voice_cards([{"speech_traits": "no entity id"}])

    chapter = normalize_chapter_content({
        "title": "第二章",
        "participant_entity_ids": ["ent_a"],
    })
    compiled = compile_style_rules(
        {},
        voice_cards=cards,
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

    chapter = normalize_chapter_content({"title": "第1章", "pov_entity_id": "ent_pov"})
    compiled = compile_style_rules(
        {},
        voice_cards=[{"entity_id": "ent_pov", "speech_traits": "克制冷静", "catchphrases": ["且慢"]}],
        chapter_content=chapter,
        entity_names={"ent_pov": "沈青"},
    )
    assert "角色 沈青" in compiled["compiled_text"]
    assert "ent_pov" not in compiled["compiled_text"]
    assert "克制冷静" in compiled["compiled_text"]

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    client.post("/api/story/projects", json={"project_id": "style-vc", "name": "StyleVC"}).raise_for_status()
    refused = client.post(
        "/api/story/blueprints/style-preview?project_id=style-vc",
        json={
            "character_voice_cards": [
                {"entity_id": "ent_pov", "speech_traits": "冷峻短句"},
            ],
            "onstage_entity_ids": ["ent_pov"],
        },
    )
    assert refused.status_code == 422
    store = StoryStateStore(tmp_path, project_id="style-vc")
    character = store.create_entity(kind="character", name="沈青")
    _save_profile(store, character, speech_traits="冷峻短句", dialogue_example="且慢")
    body = {"onstage_entity_ids": [character["id"]]}
    resp = client.post("/api/story/blueprints/style-preview?project_id=style-vc", json=body)
    assert resp.status_code == 200, resp.text
    assert "角色 沈青" in resp.json()["compiled_text"]
    assert "冷峻短句" in resp.json()["compiled_text"] and "且慢" in resp.json()["compiled_text"]
    client.post("/api/story/projects", json={"project_id": "elsewhere", "name": "Other"}).raise_for_status()
    other = client.post("/api/story/blueprints/style-preview?project_id=elsewhere", json=body)
    assert other.status_code == 200 and "冷峻短句" not in other.text


def test_plugin_blueprint_fields_reject_non_finite_floats():
    import pytest
    from backend.story_blueprint_rules import BlueprintValidationError, _plugin_blueprint_fields

    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(BlueprintValidationError):
            _plugin_blueprint_fields({"demo": {"score": bad}})
