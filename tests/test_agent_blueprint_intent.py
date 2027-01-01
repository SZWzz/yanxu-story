"""从蓝图进入普通对话和正式提案时，引用素材不替作者下指令。"""

import asyncio
from dataclasses import replace

import pytest

from backend.agent_harness import instructions_for, tool_protocol_notes_for
from backend.agent_plot_flow import bind_plot_request, planning_mode
from backend.agent_plot_range import _bounds
from backend.agent_runtime.tool_exposure_controller import ToolExposureController
from backend.agent_store import AgentConflict
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tool_routing import analyze_agent_tool_routing, bound_author_intent_text, route_agent_tools
from backend.agent_tools import build_story_tool_registry
from test_agent_blueprint_tools import _context, _env, _invoke, _snapshot


EXPLORE = [
    "只讨论这段构思。顺着人物已经做出的选择，找一个值得继续追问的问题，再给两种具体的下一步。",
    "只讨论两种可能。用不同的动作或对白接住这个片段，写出各自对人物关系和后续情节的影响。不必制造对抗。",
    "只试写这一场，约三百字，听听人物的口气。先不决定后续情节，不编排整章。",
    "只做一份可调整的章纲草案。沿用原句和留白，把还没有决定的地方列在最后。",
    "只分析已有正文和这段构思的差异。指出哪一处变化最影响后面几章，给我可以保留或调整的选项。",
]


@pytest.mark.parametrize("prompt", [
    "生成大纲", "生成蓝图", "请生成全书大纲", "帮我拟一份本章大纲。",
    "只生成本章大纲", "帮我起草章节蓝图", "给我生成一份完整的全书蓝图提案",
    "请为这本书生成一个大纲", "帮我写一份全书大纲，重点写她为什么留下来。",
    "请生成本章的蓝图。", "请拟定一份章节大纲", "生成章纲",
])
def test_direct_planning_request_is_a_proposal_not_a_manuscript(prompt):
    route = analyze_agent_tool_routing(prompt)
    assert set(route.profile_ids) == {"blueprint", "blueprint_propose"}
    assert route.author_constraints == ("candidate_only",)
    assert planning_mode(prompt, {}) == ""


@pytest.mark.parametrize("prompt", [
    "怎么生成全书大纲？", "不要生成蓝图。", "她说「生成全书大纲」。",
    "之前请生成本章大纲。", "如果生成一份全书蓝图会怎样？", "生成全书大纲？",
    "先讨论一下如何生成章纲。", "生成全书大纲，只在对话中给我候选，不修改正文、资料或已采用的蓝图。",
])
def test_discussing_or_refusing_generation_does_not_stage_a_blueprint(prompt):
    assert "blueprint_propose" not in analyze_agent_tool_routing(prompt).profile_ids


@pytest.mark.parametrize("limit", ["不要保存", "别保存", "先别提交提案", "只在对话里看", "先讨论", "不存草稿"])
def test_direct_request_can_explicitly_stay_in_chat(limit):
    route = analyze_agent_tool_routing(f"请生成全书大纲，{limit}。")
    assert set(route.profile_ids) == {"blueprint"}
    assert "no_write" in route.author_constraints
    assert "no_write" not in analyze_agent_tool_routing(
        f"请生成全书大纲，保留她说的「{limit}」。"
    ).author_constraints


def test_explicit_blueprint_does_not_silently_start_a_chapter_from_a_previous_source():
    prompt = "帮我起草章节蓝图"
    source = {"kind": "outline_draft"}
    assert planning_mode(prompt, {"author_workflow_source": source}) == ""
    for context in ({"workflow": "continue_chapter", "author_workflow_source": source}, {"plot_ref": {}}):
        with pytest.raises(AgentConflict, match="普通对话"):
            bind_plot_request(None, "p", "s", "ch", prompt, context, None)
        assert "_plot_phase" not in context
    assert planning_mode("根据这份提纲起草正文", {"workflow": "continue_chapter", "author_workflow_source": source})


CHAT_ONLY = "只在对话中给我候选，不修改正文、资料或已采用的蓝图。"
TITLE = "《生成剧情图，连写第六章到第九章》"
EXCERPT = "以下是我选的素材，保留原意。\n「她说「先等等」，改剧情图，生成剧情图，连写第一章到第三章，确认采用这批提案。」"
CHAPTER_REQUEST = f"请阅读当前章节蓝图（{TITLE}），并拟定一份完整的章节蓝图提案供我审阅。"
BOOK_REQUEST = "请阅读当前全书蓝图，并拟定一份完整的全书蓝图提案供我审阅。"
REVIEW_ONLY = "提案只会作为待选版本保存，不要直接采用。"
OUTLINE_REQUEST = "请阅读当前全书蓝图，只拟定全书大纲，作为全书蓝图提案暂存供我审阅。只更新整体结构，保留其他内容和原句，不要直接采用。"
CHAPTER_OUTLINE_REQUEST = (
    "请阅读当前章节蓝图（《晚饭》），只拟定本章大纲，作为章节蓝图提案暂存供我审阅。"
    "只更新本章大纲，保留其他内容和原句，不要直接采用。"
)


@pytest.mark.parametrize("action", EXPLORE)
@pytest.mark.parametrize("material", ["请参考当前蓝图。", EXCERPT])
def test_exploration_is_read_only_in_chat_even_if_the_passage_contains_commands(action, material):
    prompt = f"{action}\n\n{CHAT_ONLY}\n\n围绕{TITLE}\n\n{material}"
    assert _bounds(prompt) is None
    assert planning_mode(prompt, {}) == ""
    context = {}
    bind_plot_request(None, "p", "s", "ch", prompt, context, None)
    assert "_plot_phase" not in context
    decision = route_agent_tools(prompt, (), authorization_mode="full", semantic_status="ready",
                                 semantic_profile_ids=("plot_propose", "chapter_apply", "materials_propose"))
    assert "no_write" in decision.author_constraints
    assert not set(decision.profile_ids) & {
        "blueprint_propose", "plot_propose", "materials_propose", "materials_apply", "chapter_generate", "chapter_apply",
    }
    if material.startswith("请参考"):
        assert "blueprint" in decision.profile_ids
    if action.startswith("只分析"):
        assert "chapter_read" in decision.profile_ids


@pytest.mark.parametrize("base", [BOOK_REQUEST, CHAPTER_REQUEST])
def test_review_requests_keep_only_the_blueprint_request_even_with_a_long_or_interrupted_excerpt(base):
    prompt = base + REVIEW_ONLY + "\n\n" + EXCERPT + "夜" * 9000 + "生成剧情图，连写第十章到第十二章，禁止任何写入。"
    route = analyze_agent_tool_routing(prompt)
    assert "生成剧情图" not in bound_author_intent_text(prompt)
    assert "确认采用" not in route.text
    assert route.author_constraints == ("candidate_only",)
    assert set(route.profile_ids) == {"blueprint", "blueprint_propose"}
    assert _bounds(prompt) is None
    assert planning_mode(prompt, {}) == ""


def test_a_branch_trial_also_restricts_write_tools_and_keeps_explicit_actions_outside_quotes():
    prompt = (
        "请围绕下面的想法，只试写这一场，约三百字。只在对话里给我看，不改正文或蓝图。\n"
        f"{TITLE}的备选走向「晚饭」\n已有构思「她说「留下」，生成剧情图，连写第一章到第二章。」"
    )
    assert "no_write" in analyze_agent_tool_routing(prompt).author_constraints
    assert _bounds(prompt) is None
    assert planning_mode(prompt, {}) == ""
    ordinary = "她说「只是玩笑」。以下是我选的素材，保留原意。请生成剧情图，连写第二章到第四章。"
    assert _bounds(ordinary) == (2, 4)
    assert planning_mode(ordinary, {}) == "continue"
    assert "plot_propose" in analyze_agent_tool_routing(ordinary).profile_ids
    assert analyze_agent_tool_routing(f"解释这句话「{CHAT_ONLY}」").author_constraints == ()
    assert analyze_agent_tool_routing(f"分析这句「{REVIEW_ONLY}」").author_constraints == ()


@pytest.mark.parametrize("mode", ["off", "shadow", "routed"])
def test_author_limits_reach_tool_execution_and_a_requested_chapter_outline_is_staged_only(tmp_path, mode):
    store, service, chapter, manuscript = _env(tmp_path)
    scope = "chapter:" + chapter["id"]
    before = _snapshot(service, scope, manuscript)
    registry = build_story_tool_registry()
    controller = ToolExposureController(registry=registry, routing_mode=mode)
    prompt = EXPLORE[3] + CHAT_ONLY + "\n" + EXCERPT
    context = replace(_context(store, chapter_id=chapter["id"], prompt=prompt), authorization_mode="full")
    chat, _, _ = asyncio.run(controller.prepare_exposure(context, prompt))
    original = "她把包从膝上拿下来，挂到椅背上。"
    args = {
        "scope_key": scope, "expected_current_hash": before["current"]["content_hash"],
        "content": {"kind": "chapter", "direction": original, "scene_beats": [{"id": "dinner", "action": original}]},
    }
    with pytest.raises(ToolRejected, match="author_constraint_no_write"):
        _invoke("stage_blueprint_proposal", chat, args)
    assert _snapshot(service, scope, manuscript) == before

    prompt = CHAPTER_REQUEST + REVIEW_ONLY + "\n" + EXCERPT
    context = replace(_context(store, chapter_id=chapter["id"], prompt=prompt), authorization_mode="full")
    review, _, _ = asyncio.run(controller.prepare_exposure(context, prompt))
    with pytest.raises(ToolRejected, match="author_constraint_candidate_only"):
        _invoke("write_chapter", review, {"chapter_id": chapter["id"], "content": "覆盖测试"}, "attempt-write")
    target = _invoke("read_blueprint", review, {}, "read")["target"]
    result = _invoke("stage_blueprint_proposal", review, {
        **args,
        "expected_current_hash": target["current_content_hash"],
        "expected_adopted_revision_id": target["adopted_revision_id"],
        "expected_book_revision_id": target["book_revision_id"],
    })
    staged = service.draft(result["proposal"]["id"])
    assert staged["status"] == "proposed"
    assert staged["content"]["direction"] == original
    assert staged["content"]["scene_beats"][0]["action"] == original
    assert staged["content"]["scene_beats"][0]["beat_kind"] == "scene"
    after = _snapshot(service, scope, manuscript)
    assert after == {**before, "drafts": [(staged["id"], "proposed")]}


@pytest.mark.parametrize("mode", ["routed", "shadow"])
@pytest.mark.parametrize("passage", ["", "\n\n" + EXCERPT])
@pytest.mark.parametrize("request_text", [
    OUTLINE_REQUEST, CHAPTER_OUTLINE_REQUEST, CHAPTER_OUTLINE_REQUEST.replace("（《晚饭》）", ""),
    "请生成全书大纲", "帮我起草本章大纲",
])
def test_a_requested_outline_can_be_staged_without_creating_or_writing_a_chapter(tmp_path, mode, passage, request_text):
    store, service, chapter, manuscript = _env(tmp_path)
    book = request_text in (OUTLINE_REQUEST, "请生成全书大纲")
    chapter_id = None if book else chapter["id"]
    scope = "book" if book else "chapter:" + chapter_id
    before = _snapshot(service, scope, manuscript)
    chapters = store.list_chapters()
    prompt = request_text + passage
    assert planning_mode(prompt, {}) == ""
    assert _bounds(prompt) is None
    controller = ToolExposureController(registry=build_story_tool_registry(), routing_mode=mode)
    context = replace(_context(store, chapter_id=chapter_id, prompt=prompt), authorization_mode="full")
    review, _, manifest = asyncio.run(controller.prepare_exposure(context, prompt))
    assert set(manifest.profile_ids) == {"blueprint", "blueprint_propose"}
    assert manifest.author_constraints == ("candidate_only",)
    assert {"read_blueprint", "stage_blueprint_proposal"} <= set(manifest.selected_tool_names)
    target = _invoke("read_blueprint", review, {"scope_key": scope}, "read")["target"]
    outline = "她来吃一顿晚饭。\n\n父亲没揭穿她。她想留下的理由还没想好。"
    content = ({"kind": "book", "structure": outline} if book
               else {"kind": "chapter", "outline": [{"id": "dinner", "text": outline}]})
    result = _invoke("stage_blueprint_proposal", review, {
        "scope_key": scope,
        "content": content,
        "expected_current_hash": target["current_content_hash"],
        "expected_adopted_revision_id": target["adopted_revision_id"],
        "expected_book_revision_id": target["book_revision_id"],
    })
    stored = service.draft(result["proposal"]["id"])
    assert (stored["content"]["structure"] if book else stored["content"]["outline"][0]["text"]) == outline
    with pytest.raises(ToolRejected, match="author_constraint_candidate_only"):
        _invoke("manage_chapter", review, {"action": "create", "note_path": "extra.md", "title": "新章"}, "create")
    with pytest.raises(ToolRejected, match="author_constraint_candidate_only"):
        _invoke("write_chapter", review, {"chapter_id": chapter["id"], "content": "不能改动"}, "write")
    assert _snapshot(service, scope, manuscript) == {**before, "drafts": [(stored["id"], "proposed")]}
    assert store.list_chapters() == chapters


@pytest.mark.parametrize("request_text,expected", [
    ("请生成全书蓝图", ("book", False)),
    ("生成大纲", ("chapter:c1", True)),
    (CHAPTER_REQUEST, ("chapter:c1", False)),
    (BOOK_REQUEST, ("book", False)),
    (OUTLINE_REQUEST, ("book", True)),
    (CHAPTER_OUTLINE_REQUEST, ("chapter:c1", True)),
    ("请将本对话当前讨论的全书蓝图草案保存为可审阅的蓝图提案，先核对当前版本。不要采用，也不要创建资料或正文。", ("book", False)),
    ("请暂存一份完整的蓝图提案供我审阅。", ("chapter:c1", False)),
    ("如果生成全书蓝图会怎样？", None),
    ("“请生成全书蓝图”这句话如何翻译？", None),
    pytest.param("请生成全书蓝图，" + "正文示例" * 1200 + "，先别保存。" + "补充说明" * 1200, None, id="long-veto"),
    ("只看本章蓝图，不要修改。", None),
    (EXCERPT, None),
])
def test_blueprint_binding_uses_author_request_and_target_only(request_text, expected):
    from backend.agent_blueprint_intent import bind_blueprint_request

    context = {"scope": "author", "chapter_id": "c1", "_intent_policy_version": 1, "_intent_source": "author"}
    bind_blueprint_request(request_text, context)
    assert context.get("_blueprint_request") == (
        {"scope_key": expected[0], "outline_only": expected[1]} if expected else None
    )


_CHOICE = (
    "选 C，四场按刚才的走。她收好书签，把那个「等」字折在里面。不要再添怪事。"
    "门本来就半开，不能再开一次，雨还下着，别急着停。这是卷一第一天，目标两千五百到三千字。"
)
_PROPOSAL = "请拟定本章蓝图提案，四张场景卡都填完整，暂存给我审阅，先不采用。"


def test_selected_direction_followed_by_chapter_review_request_reaches_the_proposal_tool(tmp_path):
    from backend.agent_blueprint_intent import bind_blueprint_request, direct_blueprint_request
    from backend.story_creation_guidance import bind_creation_intent

    store, service, chapter, manuscript = _env(tmp_path)
    prompt = _CHOICE + _PROPOSAL
    assert direct_blueprint_request(prompt) is None
    ctx = _context(store, chapter_id=chapter["id"], prompt=prompt)
    snapshot = {**ctx.context_snapshot, "scope": "author"}
    bind_creation_intent(store, ctx.session_id, prompt, snapshot)
    bind_blueprint_request(prompt, snapshot)
    scope = "chapter:" + chapter["id"]
    assert snapshot["_blueprint_request"] == {"scope_key": scope, "outline_only": False}
    turn = ctx.agent_store.update_turn(ctx.turn_id, context=snapshot)
    attempt = ctx.agent_store.claim_attempt(turn["current_attempt_id"], worker_id="test-worker")
    controller = ToolExposureController(registry=build_story_tool_registry(), routing_mode="routed")
    ctx = replace(ctx, context_snapshot=snapshot, operation_journal=ctx.agent_store,
                  attempt_id=attempt["id"], run_id=attempt["run_id"])
    exposed, _, manifest = asyncio.run(controller.prepare_exposure(ctx, prompt))
    assert {"read_blueprint", "stage_blueprint_proposal"} <= set(manifest.selected_tool_names)
    before = _snapshot(service, scope, manuscript)
    target = _invoke("read_blueprint", exposed, {}, "read")["target"]
    result = _invoke("stage_blueprint_proposal", exposed, {
        "scope_key": scope, "content": {"kind": "chapter", "direction": "她收好书签。"},
        "expected_current_hash": target["current_content_hash"],
        "expected_adopted_revision_id": target["adopted_revision_id"],
        "expected_book_revision_id": target["book_revision_id"],
    })
    assert _snapshot(service, scope, manuscript) == {**before, "drafts": [(result["proposal"]["id"], "proposed")]}


def _chapter_discussion():
    return {
        "scope": "author", "chapter_id": "c1", "_intent_policy_version": 1, "_intent_source": "author",
        "_intent_task": "chat", "_creative_workflow_version": 1, "_workflow_context_version": 1,
        "_creation_request": {"action": "read", "chapter_steps": 1, "chapter_id": "c1"},
    }


@pytest.mark.parametrize("prompt", [
    "选B。请拟定本章蓝图提案，保留原话，暂存供我审阅。",
    "我选 A。请拟定本章蓝图提案，暂存给我审阅。",
    "选 D，沿用刚才的安排。请拟定本章蓝图提案，突出她的选择，暂存供我审阅。",
])
def test_direction_choice_allows_an_optional_chapter_detail(prompt):
    from backend.agent_blueprint_intent import bind_blueprint_request

    context = _chapter_discussion()
    bind_blueprint_request(prompt, context)
    assert context["_blueprint_request"] == {"scope_key": "chapter:c1", "outline_only": False}


@pytest.mark.parametrize("override", [
    {"_workflow_context_version": None}, {"_workflow_context_version": True},
    {"_creative_workflow_version": None}, {"_intent_source": "dispatch"},
    {"scope": "reader"}, {"chapter_id": None}, {"chapter_id": "c2"},
    {"_creation_request": {"action": "offer", "chapter_steps": 1, "chapter_id": "c1"}},
    {"write_policy": "no_write"}, {"write_policy": "no_candidate"},
])
def test_chapter_choice_requires_an_unrestricted_versioned_discussion_of_this_chapter(override):
    from backend.agent_blueprint_intent import bind_blueprint_request

    context = _chapter_discussion()
    bind_blueprint_request(_CHOICE + _PROPOSAL, context)
    assert context["_blueprint_request"] == {"scope_key": "chapter:c1", "outline_only": False}
    context.update(override)
    bind_blueprint_request(_CHOICE + _PROPOSAL, context)
    assert "_blueprint_request" not in context


@pytest.mark.parametrize("prompt", [
    "选 C。", "选 C。" + _PROPOSAL.split("，暂存")[0] + "。", "只是讨论。" + _PROPOSAL,
    "选 C，如果我这样说。" + _PROPOSAL, "选 C，她说。「" + _PROPOSAL + "」",
    "选 A，举例。" + _PROPOSAL, "选 A，不要暂存。" + _PROPOSAL,
    "选 B，先别保存。" + _PROPOSAL, "选 C，只讨论。" + _PROPOSAL,
    "选 C，请再拟全书大纲。" + _PROPOSAL, "选 C，也给第三章一份。" + _PROPOSAL,
    "选 C，下面是引文。" + _PROPOSAL, _CHOICE + "别" + _PROPOSAL, _CHOICE + _PROPOSAL + "不要提案。",
    "选 C，先不做。" + _PROPOSAL, "选 C，不要执行。" + _PROPOSAL,
    "选 C，假设我同意。" + _PROPOSAL, "选 C，前面是设想。" + _PROPOSAL,
    "选 C，以下仅为引用。" + _PROPOSAL, "选 B，以下仅作演示。" + _PROPOSAL,
    "选 C，取消。" + _PROPOSAL, "选 C。请拟定本章蓝图提案，取消，暂存给我审阅。",
    "选 C。请拟定本章蓝图提案，暂时不要，暂存给我审阅。",
    "选 C。请拟定本章蓝图提案，连同全书大纲，暂存给我审阅。",
    "选 C。请拟定本章蓝图提案，不用保存，暂存给我审阅。",
    "选 C。请拟定本章蓝图提案，直接采用，暂存给我审阅。",
    "选 C。请拟定本章蓝图提案，写入正文，暂存给我审阅。",
    "选 C。请拟定本章蓝图提案，假设我同意，暂存给我审阅。",
    _CHOICE + _PROPOSAL.replace("暂存给我审阅", "不要暂存给我审阅"),
])
def test_direction_choice_does_not_turn_discussion_or_veto_into_a_request(prompt):
    from backend.agent_blueprint_intent import bind_blueprint_request

    context = _chapter_discussion()
    bind_blueprint_request(prompt, context)
    assert "_blueprint_request" not in context


def test_bound_team_proposal_cannot_target_another_scope_with_a_valid_hash(tmp_path):
    from types import SimpleNamespace
    from backend.agent_tool_blueprints import stage_blueprint_proposal
    from test_agent_blueprint_tools import _proposal_args

    store, service, chapter, _ = _env(tmp_path)
    context = _context(store, chapter_id=chapter["id"], prompt=CHAPTER_REQUEST)
    context = replace(context, context_snapshot={
        **context.context_snapshot, "_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
        "creative_team": {"mode": "auto"}, "_creative_team_proposal": True,
        "_blueprint_request": {"scope_key": "chapter:" + chapter["id"], "outline_only": False},
    })
    context.agent_store.update_turn(context.turn_id, context=context.context_snapshot)
    with pytest.raises(ToolRejected, match="blueprint_scope_mismatch"):
        stage_blueprint_proposal(context, SimpleNamespace(**_proposal_args(service, "book", {"structure": "错范围"})))
    assert not service.drafts("book")["items"]


def test_stage_blueprint_tool_explains_that_the_authors_words_and_open_questions_belong_in_the_proposal(tmp_path):
    store, *_ = _env(tmp_path)
    tools = frozenset({"read_blueprint", "stage_blueprint_proposal"})
    context = replace(_context(store, chapter_id=None), available_tool_names=tools)
    definition = next(tool for tool in build_story_tool_registry().visible_definitions()
                      if tool.name == "stage_blueprint_proposal")
    for text in (definition.description, instructions_for(context), " ".join(tool_protocol_notes_for(tools))):
        for phrase in ("只在对话", "原句", "留白", "可选", "全书大纲", "structure", "本章大纲", "outline", "不建章"):
            assert phrase in text
