"""Selected book work only narrows the admitted turn, never a session or a different draft."""
from dataclasses import replace

import pytest

from backend.agent_blueprint_intent import bind_blueprint_request
from backend.agent_service import AgentService, _context_preparation_input_fingerprint
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_creation_guidance import bind_creation_intent
from tests.test_agent_blueprint_tools import _adopt_initial, _context, _env, _invoke, _proposal_args
from tests.test_agent_intent_workflow import _send, workspace  # noqa: F401
from tests.agent_runtime.test_core_service_flow import _said, tool_call
from backend.agent_core.types import StopReason

PROMPT = "请拟定全书蓝图提案，只改我选中的设定，交给我审阅。其他内容保留原样。"
SELECTION = {"sections": ["themes"], "character_ids": [], "base_revision_id": None}


def _with_journal(ctx, snap):
    turn = ctx.agent_store.update_turn(ctx.turn_id, context=snap)
    attempt = ctx.agent_store.claim_attempt(turn["current_attempt_id"], worker_id="test-worker")
    return replace(ctx, context_snapshot=snap, operation_journal=ctx.agent_store,
                   attempt_id=attempt["id"], run_id=attempt["run_id"])


def _bind(ctx, prompt=PROMPT, **overrides):
    from backend.agent_blueprint_intent import bind_book_settings
    snap = {"scope": "author", "write_policy": "candidate_only", "book_selection": SELECTION, **overrides}
    bind_creation_intent(ctx.store, ctx.session_id, prompt, snap)
    bind_blueprint_request(prompt, snap)
    bind_book_settings(ctx.store, prompt, snap)
    return _with_journal(ctx, snap)


@pytest.mark.parametrize("selection", [
    {"sections": []}, {"sections": ["themes", "themes"]}, {"character_ids": ["stray"]},
    {"authority": "full"}, {"sections": ["voices"]}, {"base_revision_id": 42}, {"sections": ["notes", {}]},
])
def test_selection_is_validated_before_preview_or_submission(selection):
    with pytest.raises(ValueError):
        AgentService._validate_context({"book_selection": SELECTION | selection})


def test_book_selection_bound_to_preview():
    def fingerprint(selection):
        return _context_preparation_input_fingerprint(
            "alpha", "s", {"book_selection": selection}, context_window=None, max_output_tokens=None)
    assert fingerprint(SELECTION) != fingerprint(SELECTION | {"sections": ["style"]})


@pytest.mark.parametrize("prompt", ["先只讨论。", PROMPT + "先别保存。", "请拟定全书大纲。"])
def test_selection_alone_cannot_stage(tmp_path, prompt):
    ctx = _context(_env(tmp_path)[0], chapter_id=None, prompt=prompt)
    snap = _bind(ctx, prompt, _book_settings={"mode": "compose"}).context_snapshot
    assert "_book_settings" not in snap and "_blueprint_request" not in snap
    assert snap["write_policy"] == "no_write"


def test_invalid_selection_never_degrades_to_replacement(tmp_path, monkeypatch):
    ctx = _context(_env(tmp_path)[0], chapter_id=None, prompt=PROMPT)
    with pytest.raises(ValueError):
        _bind(ctx, book_selection=SELECTION | {"base_revision_id": "old"})
    with pytest.raises(ValueError):
        _bind(ctx, book_selection=SELECTION | {"sections": ["voices"], "character_ids": ["foreign"]})
    with pytest.raises(ValueError):
        _bind(ctx, book_selection=None)
    monkeypatch.setenv("STORYIDE_BOOK_SETTINGS_DISABLED", "1")
    with pytest.raises(ValueError):
        _bind(ctx)


@pytest.mark.parametrize("overrides", [
    {"scope": "pov"}, {"scope": "project"}, {"viewer_entity_id": "other"},
    {"chapter_id": "chapter"}, {"creative_team": {"independent_branches": True}},
    {"target_selection": {"artifact_id": "old"}}, {"goal_id": "prior"}, {"recovery_continuation": {"id": "old"}},
])
def test_selected_task_requires_standalone_author_turn(tmp_path, overrides):
    ctx = _context(_env(tmp_path)[0], chapter_id=None, prompt=PROMPT)
    with pytest.raises(ValueError):
        _bind(ctx, **overrides)


def test_legacy_voice_selection_rejected_even_with_a_visible_character(tmp_path):
    store, _, _, _ = _env(tmp_path)
    actor = store.create_entity(kind="character", name="小满")
    selection = SELECTION | {"sections": ["voices"], "character_ids": [actor["id"]]}
    for prompt in ("仅讨论", PROMPT):
        with pytest.raises(ValueError, match="角色"):
            _bind(_context(store, chapter_id=None, prompt=prompt), prompt=prompt, book_selection=selection)


def test_book_task_does_not_reopen_unscoped_results(tmp_path):
    from backend.agent_runtime.artifact_read_tool import ArtifactReadArgs, session_artifact_read_tool
    ctx = _bind(_context(_env(tmp_path)[0], chapter_id=None, prompt=PROMPT))
    read = session_artifact_read_tool().handler
    for turn, value in (("prior", b"PRIVATE"), (ctx.turn_id, b"selected")):
        receipt = ctx.agent_store.put_tool_output(session_id=ctx.session_id, turn_id=turn,
                                                  source_tool_name="read_blueprint", content=value)
        args = ArtifactReadArgs(artifact_ref=receipt["artifact_id"])
        if turn == "prior":
            with pytest.raises(ToolArgsInvalid):
                read(ctx, args)
        else:
            assert "selected" in str(read(ctx, args))


def test_context_preview_rejects_unknown_voice_target(workspace):  # noqa: F811
    _, _, service, sid, _ = workspace
    with pytest.raises(ValueError, match="角色"):
        service.preview_context("alpha", sid, context={
            "query": PROMPT, "scope": "author", "write_policy": "candidate_only",
            "book_selection": SELECTION | {"sections": ["voices"], "character_ids": ["unknown"]},
        })


def test_book_lookup_never_replays_old_tool_traffic(tmp_path):
    from backend.agent_core.types import AssistantMessage, ToolResultMessage, UserMessage
    from backend.agent_runtime.runner import _workflow_request_view

    ctx = _bind(_context(_env(tmp_path)[0], chapter_id=None, prompt=PROMPT))
    old = [UserMessage(content="试读"),
           AssistantMessage(content=[tool_call("old", "read_blueprint", {})], stop_reason=StopReason.TOOL_USE),
           ToolResultMessage(tool_call_id="old", tool_name="read_blueprint")]
    current = UserMessage(content=PROMPT)
    assert _workflow_request_view(old + [current], ctx.context_snapshot) == [old[0], current]


def test_selected_book_scope_constrains_even_full_lookup(tmp_path):
    store, service, _, _ = _env(tmp_path)
    _adopt_initial(service, "book", {"author_notes": "PRIVATE", "structure": "旧稿", "themes": "旧主题"})
    revision = service.current("book")["adopted_revision_id"]
    ctx = _bind(_context(store, chapter_id=None, prompt=PROMPT),
                book_selection=SELECTION | {"base_revision_id": revision})
    ctx = replace(ctx, authorization_mode="full")
    names = {d.name for d in build_story_tool_registry().visible_definitions(ctx)}
    assert {"stage_blueprint_proposal", "read_blueprint"} <= names
    assert not names.intersection({"stage_story_changeset", "stage_style_profile", "run_bash", "write_chapter"})
    read = _invoke("read_blueprint", ctx, {"scope_key": "book"}, "read")
    assert read["content"] == {"themes": "旧主题"}
    assert read["target"]["current_content_hash"] == service.current("book")["content_hash"]
    args = _proposal_args(service, "book", {"themes": "选择"})
    with pytest.raises(ToolRejected):
        _invoke("stage_style_profile", ctx, {"style_requirements": "越界"}, "style")
    with pytest.raises((ToolArgsInvalid, ToolRejected)):
        _invoke("stage_blueprint_proposal", ctx, args | {"content": {"structure": "越界"}}, "wrong")
    action = "stage_blueprint_proposal"
    result = _invoke(action, ctx, args)
    assert service.draft(result["proposal"]["id"])["content"] == {
        **service.current("book")["content"], "themes": "选择"}
    assert _invoke(action, ctx, args) == result
    with pytest.raises(ToolRejected):
        _invoke(action, ctx, args, "second")
    assert len(service.drafts("book")["items"]) == 2


def test_compose_preview_excludes_private_material_and_uses_merged_hash(tmp_path):
    from backend.story_blueprint_rules import blueprint_content_hash
    store, service, _, _ = _env(tmp_path)
    _adopt_initial(service, "book", {"themes": "旧主题", "author_notes": "PRIVATE",
                                     "style_profile": {"voice_exemplars": ["PRIVATE"]}})
    prompt = "请生成全书蓝图。"
    ctx = _context(store, chapter_id=None, prompt=prompt)
    snap = {"scope": "author"}
    bind_creation_intent(store, ctx.session_id, prompt, snap)
    bind_blueprint_request(prompt, snap)
    from backend.agent_blueprint_intent import bind_book_settings
    bind_book_settings(store, prompt, snap)
    ctx = _with_journal(ctx, snap)
    assert snap["_book_settings"]["mode"] == "compose"
    registry = build_story_tool_registry()
    definitions = {d.name: d for d in registry.visible_definitions(ctx)}
    assert not {"compile_scene_style", "analyze_style_sample", "check_prose_style"}.intersection(definitions)
    action = "stage_blueprint_proposal"
    assert "完整蓝图" not in str(definitions[action].args_model.model_json_schema())
    assert "PRIVATE" not in str(_invoke("read_blueprint", ctx, {"scope_key": "book"}, "read"))
    args = _proposal_args(service, "book", {"themes": "新主题"})
    preview = registry.preview_call(action, ctx, args, operation_id="preview")
    assert preview["before"] == {"themes": "旧主题"}
    assert preview["after"] == {"themes": "新主题"}
    assert "PRIVATE" not in str(preview)
    expected = {**service.current("book")["content"], "themes": "新主题"}
    assert preview["approval_baseline"]["merged_content_hash"] == blueprint_content_hash(expected)
    with pytest.raises(ToolRejected):
        _invoke(action, replace(ctx, context_snapshot={}), args)
    result = _invoke(action, ctx, args)
    assert service.draft(result["proposal"]["id"])["content"] == expected


def test_selection_cannot_recover_other_voice_cards_from_a_chapter(tmp_path):
    store, _, chapter, _ = _env(tmp_path)
    ctx = _bind(_context(store, chapter_id=None, prompt=PROMPT))
    with pytest.raises(ToolRejected, match="blueprint_scope_mismatch"):
        _invoke("read_blueprint", ctx, {"scope_key": f"chapter:{chapter['id']}"})


def test_selection_does_not_stage_a_different_merge_than_the_approved_preview(tmp_path, monkeypatch):
    from backend import story_blueprint_service
    store, service, _, _ = _env(tmp_path)
    ctx = _bind(_context(store, chapter_id=None, prompt=PROMPT))
    # Simulate a changed merge result in the write transaction after the gateway preview.
    merge = story_blueprint_service.preview_book_settings
    monkeypatch.setattr(story_blueprint_service, "preview_book_settings",
                        lambda *args: {**merge(*args), "themes": "发生变化"})
    with pytest.raises(ToolRejected, match="blueprint_stale"):
        _invoke("stage_blueprint_proposal", ctx, _proposal_args(service, "book", {"themes": "已审内容"}))
    assert not service.drafts("book")["items"]


def test_bound_turn_does_not_recommend_a_second_style_proposal(tmp_path):
    from backend.agent_harness import instructions_for
    ctx = _bind(_context(_env(tmp_path)[0], chapter_id=None, prompt=PROMPT))
    instructions = instructions_for(ctx)
    assert "允许的字段为 themes" in instructions
    assert "partial style updates prefer" not in instructions


def _voice_args(actor, **fields):
    return {"entity_id": actor["id"], "source_revision": actor["revision_id"],
            "changes": {"profile": {"builtin:" + k: v for k, v in fields.items()}}, "reason": "人物对白"}


def _voice_context(actor):
    return {"scope": "author", "write_policy": "candidate_only", "voice_target": actor["id"]}


def test_selected_voice_reaches_only_the_next_onstage_scene_after_adoption(tmp_path):
    from backend.story_material_candidates import apply_selection, preview_candidate
    from tests.test_style_compiler import _instructions, _start_chapter

    store, service, chapter, actor, neighbor, path = _start_chapter(tmp_path)
    manuscript = path.read_bytes()
    _adopt_initial(service, "book", {"author_notes": "钟声的来历留白"})
    before = service.current("book")
    stage = service.stage_proposal(target_snapshot=service.current("chapter:" + chapter)["target_ref"],
                                   content={"purpose": "登门道谢"}, source={}, operation_id="chapter")
    store.update_character_profile(neighbor["id"], {"speech_traits": "慢吞吞"},
                                   expected_revision_id=neighbor["revision_id"])
    frozen = _instructions(store, chapter)["_frozen_instruction_prompts"]
    ctx = _with_journal(_context(store, chapter_id=None), _voice_context(actor))
    args = _voice_args(actor, speech_traits="用问候代替道谢", catchphrases=["吃了没？"],
                       taboo_phrases=["谢谢"], dialogue_example="给你留了饭。")
    proposal = _invoke("stage_material_change", ctx, args)
    assert proposal["status"] == "pending"
    assert "吃了没" not in str(_instructions(store, chapter))
    pid = proposal["proposal_id"]
    preview = preview_candidate(store, pid, notes_root=tmp_path)
    assert {field["path"] for field in preview["fields"]} == set(args["changes"]["profile"])
    apply_selection(store, pid, list(args["changes"]["profile"]), preview["entity_revision"],
                    preview["preview_hash"], "adopt-voice", notes_root=tmp_path)
    assert service.current("book") == before
    assert service.draft(stage["proposal"]["id"])["freshness"]["state"] == "fresh"
    assert "吃了没" not in str(_instructions(store, chapter, _frozen_instruction_prompts=frozen))
    text = _instructions(store, chapter)["compiled_style_rules"]["compiled_text"]
    assert all(phrase in text for phrase in ["吃了没", "谢谢", "慢吞吞", "给你留了饭"])
    store.update_chapter(chapter, pov_entity_id=neighbor["id"], participant_entity_ids=[])
    assert "吃了没" not in str(_instructions(store, chapter))
    assert path.read_bytes() == manuscript


def test_read_chapter_omits_archived_voice_card(tmp_path):
    store, _, chapter, _ = _env(tmp_path)
    actor = store.create_entity(kind="character", name="小满")
    store.update_chapter(chapter["id"], pov_entity_id=actor["id"])
    saved = store.update_character_profile(actor["id"], {"speech_traits": "慢慢说话"},
                                           expected_revision_id=actor["revision_id"])
    ctx = _context(store, chapter_id=chapter["id"])
    assert _invoke("read_blueprint", ctx, {}, "active")["onstage_voice_cards"]
    store.update_entity(actor["id"], expected_revision_id=saved["revision_id"], status="archived")
    assert "onstage_voice_cards" not in _invoke("read_blueprint", ctx, {}, "archived")


def test_voice_target_limits_full_mode_to_one_character_and_four_profile_fields(tmp_path):
    store, _, _, _ = _env(tmp_path)
    actor = store.create_entity(kind="character", name="小满")
    other = store.create_entity(kind="character", name="大雪")
    ctx = replace(_with_journal(_context(store, chapter_id=None), _voice_context(actor)), authorization_mode="full")
    defs = build_story_tool_registry().visible_definitions(ctx)
    assert {d.name for d in defs if d.access != "read"} == {"stage_material_change"}
    for i, args in enumerate((_voice_args(other, speech_traits="错人"), _voice_args(actor, personality="越界"),
                              _voice_args(actor) | {"changes": {"summary": "覆盖"}})):
        with pytest.raises((ToolRejected, ToolArgsInvalid)):
            _invoke("stage_material_change", ctx, args, str(i))
    assert not store.list_proposals()


@pytest.mark.asyncio
async def test_voice_task_uses_material_proposal_and_does_not_bind_next_turn(workspace):  # noqa: F811
    from backend.agent_core.messages import content_text
    story, _, service, _, _ = workspace
    actor = story.create_entity(kind="character", name="小满")
    prompt = ("请为「小满」拟一份待审的人物资料提案，只修改声音卡。先核对已保存的资料和说话方式，"
              "有依据再补充说话习惯、口头禅、禁用表达与典型对白。资料不足先问我，等我确认后再采用。")
    try:
        turn, script = await _send(workspace, "voice", prompt,
            _said(tool_call("read", "get_material_detail", {"entity_id": actor["id"]}), stop=StopReason.TOOL_USE),
            _said(tool_call("write", "stage_material_change", _voice_args(actor, speech_traits="慢")),
                  stop=StopReason.TOOL_USE), context=_voice_context(actor))
        assert "builtin:speech_traits" in content_text(script.calls[0][1].messages[0].content)
        assert "_book_settings" not in turn["context"]
        assert len(story.list_proposals(status="pending")) == 1
        assert not story.get_character_profile(actor["id"])["profile"]
        follow, _ = await _send(workspace, "after-voice", "我们再聊聊")
        assert "voice_target" not in follow["context"]
    finally:
        await service.shutdown()


@pytest.mark.parametrize("override", [{"scope": "pov"}, {"voice_target": "lost"}, {"write_policy": "direct"},
                                      {"book_selection": SELECTION}, {"voice_target": []}])
def test_voice_target_preview_requires_review_mode_and_active_local_character(workspace, override):  # noqa: F811
    story, _, service, sid, _ = workspace
    actor = story.create_entity(kind="character", name="小满")
    with pytest.raises(ValueError):
        service.preview_context("alpha", sid, context={"query": "拟一张声音卡", **_voice_context(actor), **override})


@pytest.mark.asyncio
async def test_selected_task_round_trip_and_no_inheritance(workspace):  # noqa: F811
    story, _, service, sid, _ = workspace
    blueprints = story.blueprint_service()
    args = _proposal_args(blueprints, "book", {"themes": "选择"})
    try:
        turn, _ = await _send(workspace, "settings", PROMPT,
                              _said(tool_call("read", "read_blueprint", {"scope_key": "book"}), stop=StopReason.TOOL_USE),
                              _said(tool_call("write", "stage_blueprint_proposal", args), stop=StopReason.TOOL_USE),
                              context={"scope": "author", "write_policy": "candidate_only", "book_selection": SELECTION})
        assert turn["context"]["_book_settings"]["sections"] == ["themes"]
        assert "_book_settings" not in service._store("alpha").public_turn(turn)["context"]
        assert len(blueprints.drafts("book")["items"]) == 1
        assert blueprints.current("book")["alignment"] == "empty"
        assert not story.list_commits()
        follow, _ = await _send(workspace, "after", "这段很好")
        assert "book_selection" not in follow["context"] and "_book_settings" not in follow["context"]
    finally:
        await service.shutdown()


@pytest.mark.parametrize(("prompt", "expected"), [
    ("为小满拟一张声音卡", "materials_propose"),
    ("修改小满的声音卡", "materials_propose"),
    ("给小满补充口头禅", "materials_propose"),
    ("看看小满的声音卡", "materials_read"),
    ("只讨论小满的说话方式，别修改资料", "materials_read"),
    ("解释一下怎么拟角色声音卡", "materials_read"),
])
def test_voice_chat_routes_to_character_materials(prompt, expected):
    from backend.agent_tool_routing import analyze_agent_tool_routing

    result = analyze_agent_tool_routing(prompt)
    assert expected in result.profile_ids
    assert not set(result.profile_ids).intersection({"materials_write", "materials_apply", "blueprint_propose"})
    if expected == "materials_read":
        assert "materials_propose" not in result.profile_ids


def test_voice_in_scene_or_quote_never_grants_a_material_write():
    from backend.agent_tool_routing import analyze_agent_tool_routing

    for prompt in ("写一段典型对白，表现人物的说话方式", "他低声说「给我补充口头禅」", "先别改声音卡"):
        assert not set(analyze_agent_tool_routing(prompt).profile_ids).intersection(
            {"materials_propose", "materials_write", "materials_apply"})
