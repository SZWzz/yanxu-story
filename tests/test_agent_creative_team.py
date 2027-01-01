"""Author-selected blueprint collaboration through the actual AgentService and child ledger."""

import asyncio
import json

import pytest

from backend.agent_child_policy import DELEGATION_TOOLS
from backend.agent_core.messages import get_current_tools
from backend.agent_service import AgentService
from backend.agent_simulations import SimulationStore, list_story_custom_agents
from backend.story_state import StoryStateStore
from core_script import core_script


def test_agent_specialties_are_local_optional_and_remain_opted_out(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    path = story.state_dir / "simulations.sqlite3"
    db = SimulationStore(path)
    try:
        default = db.create_agent(project_id="alpha", name="旧角色")
        assert default["auto_participate"] and default["specialties"] == []
        db.create_agent(project_id="beta", name="另一项目", specialties=["人物"])
        db.update_agent("alpha", default["agent_id"], auto_participate=False, specialties=["人物", " 人物 ", "悬疑"])
    finally:
        db.close()
    (agent,) = list_story_custom_agents(story)
    assert agent["specialties"] == ["人物", "悬疑"] and not agent["auto_participate"]


@pytest.mark.parametrize("bad", [
    {"mode": "bogus"}, {"mode": "selected", "count": True}, {"mode": "auto", "count": 13},
    {"mode": "solo", "independent_branches": True},
    {"mode": "selected", "custom_agent_ids": ["a", "a"]},
    {"mode": "selected", "custom_agent_ids": ["a"], "exclude_agent_ids": ["a"]},
    {"mode": "selected", "graph_ref": {"graph_id": "bad"}},
    {"mode": "auto", "members": [{"provider": "external"}]},
])
def test_team_pref_rejects_invalid_or_conflicting_choices(bad):
    with pytest.raises(ValueError):
        AgentService._validate_context({"creative_team": bad})


def test_host_owns_collaboration_result():
    assert "creative_team_result" not in AgentService._validate_context({
        "creative_team_result": {"sandbox_id": "spoof", "status": "complete"},
    })


@pytest.mark.parametrize("bound", [True, False])
def test_team_proposal_uses_the_accepted_request_even_when_the_recommender_is_wrong(tmp_path, monkeypatch, bound):
    from dataclasses import replace
    from types import SimpleNamespace
    from backend import agent_creative_team
    from backend.agent_tools import build_story_tool_registry
    from test_agent_blueprint_tools import _context, _env

    story, *_ = _env(tmp_path)
    prompt = "请生成全书大纲" if bound else "这个构思很有意思"
    context = _context(story, chapter_id=None, prompt=prompt)
    snapshot = {"scope": "author", "creative_team": {"mode": "selected"},
                "_intent_policy_version": 1, "_intent_source": "author"}
    if bound:
        snapshot["_blueprint_request"] = {"scope_key": "book", "outline_only": True}
    monkeypatch.setattr(agent_creative_team, "analyze_agent_tool_routing", lambda _: SimpleNamespace(
        profile_ids=() if bound else ("blueprint_propose",), author_constraints=(),
    ), raising=False)
    parent = agent_creative_team.restrict_parent(
        replace(context, context_snapshot=snapshot), build_story_tool_registry(), prompt,
        {"status": "complete", "members": [{"status": "succeeded"}]},
    )
    assert parent.context_snapshot["_creative_team_proposal"] is bound
    assert ("stage_blueprint_proposal" in parent.allowed_tool_names) is bound
    assert "write_chapter" not in parent.allowed_tool_names


@pytest.mark.parametrize("changes", [
    {"scope": "pov"}, {"story_position_id": "earlier"}, {"reader_position_id": "earlier"},
    {"_intent_source": "dispatch"}, {"write_policy": "no_candidate"},
    {"creative_team": {"mode": "selected", "independent_branches": True}},
])
def test_bound_team_proposal_still_requires_an_eligible_author_and_team(tmp_path, changes):
    from dataclasses import replace
    from backend.agent_creative_team import restrict_parent
    from backend.agent_tools import build_story_tool_registry
    from test_agent_blueprint_tools import _context, _env

    story, *_ = _env(tmp_path)
    prompt = "请生成全书蓝图"
    context = _context(story, chapter_id=None, prompt=prompt)
    snapshot = {"scope": "author", "creative_team": {"mode": "selected"},
                "_intent_policy_version": 1, "_intent_source": "author",
                "_blueprint_request": {"scope_key": "book", "outline_only": False}, **changes}
    parent = restrict_parent(replace(context, context_snapshot=snapshot), build_story_tool_registry(),
                             prompt, {"status": "complete", "members": [{"status": "succeeded"}]})
    assert not parent.context_snapshot["_creative_team_proposal"]
    assert "stage_blueprint_proposal" not in parent.allowed_tool_names


def test_priority_explicit_then_specialty_then_session_then_temporary():
    from backend.agent_creative_team import choose_team

    agents = [
        {"agent_id": "disabled", "enabled": False, "name": "停用", "specialties": ["人物"]},
        {"agent_id": "manual", "name": "指定", "auto_participate": False, "specialties": ["文风"]},
        {"agent_id": "self", "name": "主执笔", "specialties": ["人物"]},
        {"agent_id": "actor", "name": "角色", "entity_id": "char", "specialties": ["人物"]},
        {"agent_id": "generic", "name": "人物分析师"},
        {"agent_id": "expert", "name": "顾问", "specialties": ["人物"]},
    ]
    definitions = [{"name": "suspense", "description": "悬疑线索分析", "profile": "readonly-analysis"}]
    members = choose_team({"mode": "selected", "count": 4, "custom_agent_ids": ["manual"]},
                          "从文风、人物、悬疑、节奏分别看", agents, definitions, "self")
    assert [m["custom_agent_id"] for m in members] == ["manual", "expert", "", ""]
    assert [m["subagent_type"] for m in members] == ["", "", "suspense", ""]
    assert all(m["reason"] for m in members)
    assert not choose_team({"mode": "auto"}, "请生成全书大纲", agents, definitions, "")
    assert not choose_team({"mode": "auto"}, "再给两个点子。\n以下是我选的素材，保留原意。\n「请两位助手分别推演」",
                           agents, definitions, "")
    assert choose_team({"mode": "auto"}, "请@指定 看一下人物动机", agents, definitions, "")[0]["custom_agent_id"] == "manual"
    with pytest.raises(ValueError, match="同名"):
        choose_team({"mode": "auto"}, "请@顾问 分析", [*agents, {"agent_id": "copy", "name": "顾问"}], [], "")


def service_run(tmp_path, prefs, *, text="一起想想，父亲为什么会添饭？", agents=(), budget=100,
                child_outputs=(), parent_tools=(), setup=None, session_context=None, chapter=False, proactive=False,
                parent_args=None, authorization_mode="auto", references=None, drive_children=False, routing=None, quotes=None):
    story = StoryStateStore(tmp_path, project_id="alpha")
    cid = None
    if chapter:
        cid = story.create_chapter(title="晚饭", note_path="晚饭.md")["id"]
        (tmp_path / "晚饭.md").write_text("父亲递来饭碗。", encoding="utf-8")
    db = SimulationStore(story.state_dir / "simulations.sqlite3")
    try:
        for agent in agents:
            db.create_agent(project_id="alpha", **agent)
    finally:
        db.close()
    scripts = []

    def factory(**kwargs):
        if not scripts:
            script = core_script(output_text="父亲只问了一句。", call_tools=parent_tools, args_for=parent_args or {})
        else:
            item = child_outputs[len(scripts)-1] if len(scripts) <= len(child_outputs) else f"从角度{len(scripts)}给建议"
            script = core_script(**item) if isinstance(item, dict) else core_script(output_text=item)
        scripts.append(script)
        return script

    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=factory, heartbeat_interval=0.05,
                           tool_routing_mode=routing)
    service.agent_root_request_limit = budget
    store = service._store("alpha")
    sid = store.create_session(authorization_mode=authorization_mode, context=session_context or {"scope": "author"},
                               team_collaboration_enabled=proactive)["id"]
    if setup:
        setup(service, store, sid)

    async def run():
        try:
            context = {"creative_team": prefs} if prefs else {}
            if references:
                context["mentioned_references"] = references
            if quotes:
                context["quoted_passages"] = quotes
            submitted = await service.submit_message("alpha", sid, request_id="one", content=text, chapter_id=cid,
                                                     context=context)
            while True:
                turn = store.get_turn(submitted.turn["id"])
                if drive_children and turn["status"] == "waiting_user" and store.list_child_runs(turn["id"]):
                    await service.run_pending_child_runs("alpha")
                    await asyncio.sleep(0.01)
                    continue
                if turn["status"] in {"succeeded", "failed", "cancelled", "waiting_user"}:
                    assert store.get_session(sid)["team_collaboration_enabled"] == proactive
                    return turn, store.list_child_runs(turn["id"]), scripts
                await asyncio.sleep(0.01)
        finally:
            await service.shutdown()

    return asyncio.run(asyncio.wait_for(run(), 12))


def chapter_ref(tmp_path, project="alpha"):
    story = StoryStateStore(tmp_path, project_id=project)
    row = story.create_chapter(title="第二章 夜航记", note_path="第一卷/第二章.md")
    return {"kind": "chapter", "source_id": "chapter:" + row["id"], "label": row["title"], "detail": row["note_path"]}


CHAPTER_CHECK = "@第二章 夜航记 核对下第二章的上章结尾和下章开头"


@pytest.mark.parametrize("collision", [False, True])
def test_chapter_mention_does_not_request_an_expert_or_change_the_prompt(tmp_path, collision):
    ref = chapter_ref(tmp_path)
    agent = {"name": "第二章", "agent_id": "false-invite", "auto_participate": False}
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text=CHAPTER_CHECK, references=[ref],
                                      agents=[agent] if collision else [], proactive=True)
    assert turn["status"] == "succeeded" and not rows and len(scripts) == 1
    assert "creative_team_result" not in turn["context"]
    assert turn["prompt"] == CHAPTER_CHECK and turn["context"]["mentioned_references"] == [ref]
    supplied = str(scripts[0].calls[0])
    assert "false-invite" not in supplied and CHAPTER_CHECK in supplied and ref["source_id"] in supplied


def test_team_still_resolves_the_explicit_invitee_among_selected_references(tmp_path):
    from backend.agent_creative_team import collaboration_prompt
    from backend.document_store import DocumentStore
    from test_story_plot import blueprint

    chapter = chapter_ref(tmp_path)
    story = StoryStateStore(tmp_path, project_id="alpha")
    entity = story.create_entity(kind="character", name="余安")
    place = story.create_entity(kind="location", name="旧渡口")
    doc = DocumentStore(story).register("设定/船员 手册.md")
    chapter_id = chapter["source_id"].split(":")[1]
    blueprint(story, chapter_id)
    chapter["label"] = title = story.get_chapter(chapter_id)["title"]
    refs = [
        chapter,
        {"kind": "character", "source_id": "entity:" + entity["id"], "label": entity["name"]},
        {"kind": "place", "source_id": "entity:" + place["id"], "label": place["name"]},
        {"kind": "document", "source_id": "document:" + doc["document_id"], "label": "船员 手册"},
        {"kind": "blueprint", "source_id": "blueprint:" + chapter["source_id"], "label": f"第1章蓝图 · {title}"},
    ]
    prompt = f"请@晚风 核对 ＠余安、@旧渡口 与 @船员 手册，参考 @第1章蓝图 · {title} @{title}。"
    assert collaboration_prompt(story, {"prompt": prompt, "context": {"mentioned_references": refs}}).count("@") == 1
    agent = {"name": "晚风", "agent_id": "manual", "auto_participate": False}
    turn, rows, _ = service_run(tmp_path, {"mode": "auto"}, text=prompt, references=refs, agents=[agent])
    assert turn["status"] == "succeeded", turn.get("error_message")
    assert len(rows) == 1 and turn["context"]["creative_team_result"]["members"][0]["custom_agent_id"] == "manual"


@pytest.mark.parametrize("mode,count", [("solo", 0), ("selected", 2), ("auto", 2)])
def test_material_mention_preserves_the_remaining_team_request(tmp_path, mode, count):
    text = "@第二章 夜航记 " + ("请两位助手检查" if mode == "auto" else "检查")
    turn, rows, _ = service_run(tmp_path, {"mode": mode}, text=text, references=[chapter_ref(tmp_path)])
    assert turn["status"] == "succeeded" and len(rows) == count


@pytest.mark.parametrize("variant", ["different_project", "forged_label", "unrelated", "extra_unknown"])
def test_unverified_or_additional_mentions_do_not_hide_bad_invitations(tmp_path, variant):
    ref = chapter_ref(tmp_path, project="beta" if variant == "different_project" else "alpha")
    text = CHAPTER_CHECK
    if variant == "forged_label":
        ref["label"] = "第二章"
    if variant == "unrelated":
        text = "@第二章 夜航记外传 核对结尾"
    if variant == "extra_unknown":
        text += " @不存在"
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text=text, references=[ref])
    assert turn["error_code"] == "creative_team_unavailable" and "找不到点名" in turn["error_message"]
    assert not rows and not any(s.calls for s in scripts)


@pytest.mark.parametrize("mode,extra", [
    ("auto", ""), ("auto", " @没有这位助手"), ("auto", " 请两位助手核对"), ("selected", ""),
])
def test_explicit_retry_only_recovers_old_auto_chapter_mention_failure(tmp_path, monkeypatch, mode, extra):
    from backend import agent_creative_dispatch

    ref = chapter_ref(tmp_path)

    with monkeypatch.context() as patch:
        patch.setattr(agent_creative_dispatch, "collaboration_prompt", lambda story, turn: turn["prompt"])
        failed, rows, _ = service_run(tmp_path, {"mode": mode}, text=CHAPTER_CHECK + extra, references=[ref])
    assert not rows and failed["error_code"] == "creative_team_unavailable"
    story = StoryStateStore(tmp_path, project_id="alpha")
    script = core_script(output_text="已核对承接。")
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    store = service._store("alpha")

    async def retry():
        try:
            await service.retry("alpha", failed["session_id"], failed["id"])
            while (turn := store.get_turn(failed["id"]))["status"] in {"queued", "running"}:
                await asyncio.sleep(0.01)
            return turn
        finally:
            await service.shutdown()

    retried = asyncio.run(asyncio.wait_for(retry(), 12))
    assert not store.list_child_runs(failed["id"])
    if mode != "auto" or extra:
        assert retried["error_code"] == "creative_team_unavailable" and not script.calls
        assert retried["context"]["creative_team_result"] == failed["context"]["creative_team_result"]
        return
    assert retried["status"] == "succeeded" and len(script.calls) == 1
    assert "creative_team_result" not in retried["context"]
    assert retried["context"]["mentioned_references"] == [ref]
    assert [a["status"] for a in store.list_attempts(failed["id"])] == ["failed", "succeeded"]


@pytest.mark.parametrize("mode", ["auto", "solo"])
def test_simple_creative_request_starts_no_children_and_only_auto_can_consult(tmp_path, mode):
    turn, rows, scripts = service_run(tmp_path, {"mode": mode}, text="请生成全书大纲。")
    assert turn["status"] == "succeeded", turn.get("error_message")
    assert not rows and len(scripts) == 1
    available = set(DELEGATION_TOOLS).intersection(tool.name for tool in get_current_tools(scripts[0].calls[0].messages))
    if mode == "solo":
        assert turn["context"]["creative_team_result"]["status"] == "solo"
        assert not available
    else:
        assert "creative_team_result" not in turn["context"]
        assert available == {"delegate_readonly_analysis"}


def test_two_real_children_have_separate_readonly_grants_and_feed_one_parent(tmp_path):
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected"})
    assert len(rows) == 2, (turn.get("error_message"), turn["status"])
    assert all(row["profile"] == "readonly-analysis" and row["budget_reserved"] == 3 for row in rows)
    assert len(scripts) == 3 and turn["status"] == "succeeded"
    result = turn["context"]["creative_team_result"]
    assert result["status"] == "complete", result
    assert {m["child_run_id"] for m in result["members"]} == {r["child_run_id"] for r in rows}
    parent = str(scripts[0].calls[0])
    assert "从角度1给建议" in parent and "从角度2给建议" in parent
    assert all("从角度" not in str(script.calls[0].messages) for script in scripts[1:])


@pytest.mark.parametrize("prefs,budget", [
    ({"mode": "selected"}, 7),
    ({"mode": "selected", "custom_agent_ids": ["nobody"]}, 100),
])
def test_explicit_shortfall_never_impersonates_an_unavailable_expert(tmp_path, prefs, budget):
    turn, rows, scripts = service_run(tmp_path, prefs, budget=budget)
    assert not rows and not any(s.calls for s in scripts)
    assert turn["status"] == "failed"
    assert turn["context"]["creative_team_result"]["status"] == "failed"


def test_partial_failure_reports_only_real_contributions(tmp_path):
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected"},
                                     child_outputs=["先留白", {"error": "provider not ready"}])
    assert len(rows) == 2
    result = turn["context"]["creative_team_result"]
    assert result["status"] == "partial" and sum(m["status"] == "succeeded" for m in result["members"]) == 1
    assert "先留白" in str(scripts[0].calls[0]) and "1 位未完成" in result["note"]


def test_independent_branch_snapshot_shared_without_graph_or_manuscript_write(tmp_path, monkeypatch):
    from backend import story_branch_sandbox
    saved = []
    ref = {"graph_id": "g", "revision": 4, "route_id": "main", "node_ids": ["door"]}

    def prepare(store, **kwargs):
        assert kwargs["graph_ref"] == ref
        return {"model_prompt": "同一版晚饭，汽笛响起。"}

    def save(store, **kwargs):
        saved.append(kwargs)
        return {"sandbox_id": "two-routes"}

    monkeypatch.setattr(story_branch_sandbox, "prepare_team_sandbox", prepare, raising=False)
    monkeypatch.setattr(story_branch_sandbox, "save_team_sandbox", save, raising=False)
    outputs = [json.dumps({"title": t, "summary": "她决定再等一会。"}, ensure_ascii=False) for t in ("添饭", "盛汤")]
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "independent_branches": True, "graph_ref": ref},
                                     text="请两位助手分别推演", child_outputs=outputs, chapter=True)
    assert len(saved) == 1, (turn["status"], turn["error_message"])
    assert saved[0]["request_id"] == turn["id"]
    assert [r["branch"]["title"] for r in saved[0]["results"]] == ["添饭", "盛汤"]
    assert len(rows) == 2 and all("同一版晚饭" in str(s.calls[0].messages) for s in scripts[1:])
    assert turn["context"]["creative_team_result"]["sandbox_id"] == "two-routes"
    assert (tmp_path / "晚饭.md").read_text(encoding="utf-8") == "父亲递来饭碗。"


def test_actual_team_sandbox_is_readable_and_writes_no_blueprints_or_prose(tmp_path):
    from backend.story_branch_sandbox import get_branch_sandbox

    outputs = [json.dumps({"title": tag, "summary": "末班船开了。", "suggested_beats": [
        {"title": "她又坐下"}, {"title": "他把饭铲放回去"},
    ]}, ensure_ascii=False) for tag in ("等待", "添饭")]
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "independent_branches": True},
                                     text="分别推演两种走向。", chapter=True, child_outputs=outputs)
    result = turn["context"]["creative_team_result"]
    assert result["status"] == "complete", result
    story = StoryStateStore(tmp_path, project_id="alpha")
    sandbox = get_branch_sandbox(story, chapter_id=turn["chapter_id"], sandbox_id=result["sandbox_id"], notes_root=tmp_path)
    assert len(rows) == len(sandbox["branches"]) == 2
    assert [b["child_run_id"] for b in sandbox["branches"]] == [m["child_run_id"] for m in result["members"]]
    assert all(len(b["suggested_beats"]) == 2 for b in sandbox["branches"])
    assert not story.blueprint_service().drafts("chapter:" + turn["chapter_id"])["items"]
    assert (tmp_path / "晚饭.md").read_text(encoding="utf-8") == "父亲递来饭碗。"
    assert all(row["result"]["checked"][0]["version"] == rows[0]["result"]["checked"][0]["version"] for row in rows)


def test_invited_expert_keeps_own_tool_allowlist_and_cannot_dispatch_more(tmp_path):
    expert = {"agent_id": "editor", "name": "文风顾问", "allowed_tools": ["read_chapter"],
              "persona_prompt": "只谈话里没说出的意思", "max_requests": 2, "auto_participate": False}
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "custom_agent_ids": ["editor"]},
                                     agents=[expert], text="只讨论人物动机")
    assert turn["status"] == "succeeded" and len(rows) == 1
    assert rows[0]["budget_reserved"] == 2
    assert set(rows[0]["tools"]) - set(rows[0]["dependency_tools"]) == {"read_chapter"}
    assert "只谈话里没说出的意思" in str(scripts[1].calls[0])
    assert "只谈话里没说出的意思" not in str(scripts[0].calls[0])
    assert not set(DELEGATION_TOOLS).intersection(t.name for t in get_current_tools(scripts[0].calls[0].messages))


def test_session_role_has_only_declared_readers_and_its_selected_model_tier(tmp_path):
    def setup(host, store, sid):
        store.save_session_subagent_definition(sid, {"name": "continuity", "description": "衔接检查",
            "tools": ["read_chapter"], "system_prompt": "检查门锁前后状态", "model_tier": "fast"})

    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "subagent_types": ["continuity"]}, setup=setup)
    assert turn["status"] == "succeeded" and rows[0]["options"]["model_tier"] == "fast"
    assert "检查门锁前后状态" in str(scripts[1].calls[0])
    assert set(rows[0]["tools"]) - set(rows[0]["dependency_tools"]) == {"read_chapter"}


def test_selected_ordinary_request_is_not_silently_rerouted_to_formal_graph(tmp_path):
    from backend.agent_plot_flow import bind_plot_request
    from backend.agent_store import AgentConflict

    team = {"mode": "selected", "independent_branches": True}
    with pytest.raises(AgentConflict, match="推演"):
        bind_plot_request(None, "alpha", "sid", "chapter", "起草整章", {"creative_team": team}, None)
    context = {"creative_team": team}
    bind_plot_request(None, "alpha", "sid", "chapter", "重新推演两个方向", context, None)
    assert "_plot_phase" not in context


def test_stale_or_malicious_delegation_request_is_refused_even_when_a_tool_is_invoked_directly(tmp_path):
    from backend.agent_tool_outcomes import ToolRejected
    from test_agent_blueprint_tools import _context, _env, _invoke
    from dataclasses import replace

    story, _, _, _ = _env(tmp_path)
    ctx = replace(_context(story, chapter_id=None), context_snapshot={"creative_team": {"mode": "solo"}})
    with pytest.raises(ToolRejected, match="本轮"):
        _invoke("define_subagent", ctx, {"name": "someone", "description": "新建助手", "system_prompt": "分析"})


def test_creative_team_can_stage_only_one_reviewable_proposal_even_across_tool_call_ids(tmp_path):
    from dataclasses import replace
    from test_agent_blueprint_tools import _context, _env, _invoke, _proposal_args, _snapshot
    from backend.agent_tool_outcomes import ToolRejected

    story, service, _, file = _env(tmp_path)
    context = _context(story, chapter_id=None, prompt="请生成全书大纲")
    snapshot = {"creative_team": {"mode": "selected"}, "creative_team_result": {"status": "complete"}}
    context.agent_store.update_turn(context.turn_id, context=snapshot)
    ctx = replace(context, context_snapshot={**snapshot, "_creative_team_proposal": True})
    before = _snapshot(service, "book", file)
    args = _proposal_args(service, "book", {"structure": "她选择留下。"})
    _invoke("stage_blueprint_proposal", ctx, args, "call1")
    with pytest.raises(ToolRejected):
        _invoke("stage_blueprint_proposal", ctx, {**args, "content": {"structure": "她上了船。"}}, "call2")
    after = _snapshot(service, "book", file)
    assert len(after.pop("drafts")) == 1
    before.pop("drafts")
    assert after == before


def test_team_proposal_target_and_outline_survive_the_actual_turn(tmp_path):
    from test_agent_blueprint_tools import BOOK_OUTLINE, _proposal_args

    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="晚饭")
    service = story.blueprint_service()
    args = _proposal_args(service, "book", {"structure": "父亲添饭。", "premise": "模型临时猜测。"})
    turn, rows, _ = service_run(
        tmp_path, {"mode": "selected"}, text=BOOK_OUTLINE, routing="routed",
        parent_tools=["stage_blueprint_proposal"], parent_args={"stage_blueprint_proposal": args},
    )
    assert len(rows) == 2 and turn["status"] == "succeeded", turn.get("error_message")
    assert turn["context"]["_blueprint_request"] == {"scope_key": "book", "outline_only": True}
    draft, = service.drafts("book")["items"]
    saved = service.draft(draft["id"])
    assert saved["status"] == "proposed" and saved["content"]["structure"] == "父亲添饭。"
    assert saved["content"].get("premise") != "模型临时猜测。"
    assert service.current("book")["alignment"] == "empty"


def test_auto_respects_named_collaborators_and_ignores_inline_quoted_names():
    from backend.agent_creative_team import choose_team

    agents = [{"agent_id": "x", "name": "小雪"}, {"agent_id": "y", "name": "阿成"}]
    selected = choose_team({"mode": "auto"}, "请小雪和阿成分别看看人物关系。", agents, [], "")
    assert [m["custom_agent_id"] for m in selected] == ["x", "y"]
    assert not choose_team({"mode": "auto"}, "她说「请小雪和阿成分别看看人物关系。」", agents, [], "")


def test_invalid_team_output_is_not_a_success_and_never_uses_templates(tmp_path):
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "independent_branches": True},
                                     child_outputs=['{"title":"缺少梗概"}', '不是 JSON'], chapter=True)
    result = turn["context"]["creative_team_result"]
    assert result["status"] == "failed" and all(m["status"] == "invalid_output" for m in result["members"])
    assert "sandbox_id" not in result and not scripts[0].calls


def test_partial_team_does_not_offer_staging_and_unknown_branch_save_is_not_replayed(tmp_path, monkeypatch):
    from backend import story_branch_sandbox

    calls = []

    def save(*_args, **kwargs):
        calls.append(kwargs)
        raise OSError("reply lost")

    monkeypatch.setattr(story_branch_sandbox, "save_team_sandbox", save)
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "independent_branches": True},
                                     child_outputs=['{"title":"添饭","summary":"留下。"}', '无效'], chapter=True)
    result = turn["context"]["creative_team_result"]
    assert result["status"] == "outcome_unknown" and len(calls) == 1
    assert "sandbox_id" not in result and not scripts[0].calls


def test_expert_without_blueprint_access_cannot_receive_the_branch_source(tmp_path):
    agent = {"agent_id": "listener", "name": "听者", "allowed_tools": ["read_chapter"]}
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "independent_branches": True,
                                     "custom_agent_ids": ["listener"]}, agents=[agent], chapter=True)
    assert not rows and not any(s.calls for s in scripts)
    assert "权限" in turn["error_message"]


def test_team_receipt_is_published_once_without_private_source_or_raw_model_answers(tmp_path):
    from backend.agent_store import AgentStore
    turn, _, _ = service_run(tmp_path, {"mode": "selected"}, child_outputs=["一份意见", "另一份意见"])
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    events = store.list_events(turn["session_id"])
    receipts = [event for event in events if event["type"] == "creative_team_settled"]
    assert len(receipts) == 1
    assert receipts[0]["payload"]["creative_team_result"] == turn["context"]["creative_team_result"]
    assert "一份意见" not in str(receipts)


@pytest.mark.parametrize("proactive", [True, False])
@pytest.mark.parametrize("request_text", ["看看资料有没有矛盾", "请后台核查这两条资料"])
def test_auto_does_not_replace_existing_delegation_for_ordinary_review(tmp_path, proactive, request_text):
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text=request_text, proactive=proactive)
    assert not rows and turn["status"] == "succeeded"
    tools = [tool.name for tool in get_current_tools(scripts[0].calls[0].messages)]
    assert "delegate_readonly_analysis" in tools
    assert "creative_team_result" not in turn["context"]
    assert ("Team collaboration mode is active" in str(scripts[0].calls[0])) == proactive


@pytest.mark.parametrize("prefs,text,count", [
    ({"mode": "auto"}, "请@小雪 核对资料", 1),
    ({"mode": "selected"}, "看看资料有没有矛盾", 2),
    ({"mode": "auto"}, "你自己来核对资料", 0),
    ({"mode": "auto"}, "只让主执笔处理", 0),
    ({"mode": "solo"}, "请@小雪 核对资料", 0),
])
def test_active_team_cannot_override_explicit_creative_choice(tmp_path, prefs, text, count):
    turn, rows, scripts = service_run(tmp_path, prefs, text=text, proactive=True, agents=[{"name": "小雪"}])
    assert turn["status"] == "succeeded" and len(rows) == count
    assert "Team collaboration mode is active" not in str(scripts[0].calls[0])
    assert not set(DELEGATION_TOOLS).intersection(tool.name for tool in get_current_tools(scripts[0].calls[0].messages))


@pytest.mark.parametrize("role", ["project", "session"])
def test_blueprint_only_expert_never_gets_resource_and_character_knowledge(tmp_path, role, monkeypatch):
    from backend import story_branch_sandbox

    calls = []

    def prepare(*args, **kwargs):
        calls.append(kwargs)
        return {"model_prompt": "只有作者知道的记忆"}

    def setup(host, store, sid):
        store.save_session_subagent_definition(sid, {
            "name": "outline", "description": "只核对大纲", "tools": ["read_blueprint"],
            "system_prompt": "核对大纲",
        })

    monkeypatch.setattr(story_branch_sandbox, "prepare_team_sandbox", prepare)
    agent = {"agent_id": "expert", "name": "纲要", "allowed_tools": ["read_blueprint"]}
    target = {"custom_agent_ids": ["expert"]} if role == "project" else {"subagent_types": ["outline"]}
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "independent_branches": True, **target},
                                     chapter=True, agents=[agent], setup=setup)
    assert not calls and not rows and not any(s.calls for s in scripts)
    assert turn["status"] == "failed"
    assert "权限" in turn["context"]["creative_team_result"]["note"]


@pytest.mark.parametrize("text,named", [
    ("看看资料有没有矛盾", False),
    ("她指着信封说「请@晚风 核对」。", False),
    ("请@晚风 核对资料", True),
])
def test_active_team_does_not_offer_or_silently_dispatch_manual_expert(tmp_path, text, named):
    expert = {"agent_id": "manual-only", "name": "晚风", "auto_participate": False}
    tool = "delegate_readonly_analysis"
    turn, rows, scripts = service_run(tmp_path, None, text=text, agents=[expert], proactive=True,
                                     authorization_mode="full", parent_tools=[tool], parent_args={tool: {
                                         "instruction": "核对章节", "tools": ["read_chapter"],
                                         "custom_agent_id": expert["agent_id"], "budget": 2,
                                     }})
    assert ("manual-only" in str(scripts[0].calls[0])) == named
    assert len(rows) == int(named)
    assert turn["status"] in {"succeeded", "waiting_user"} if named else turn["status"] == "succeeded"


@pytest.mark.parametrize("request_text", [
    "请去 AI 味专家和文风一致性检查专家分别看看。",
    "让去ai味专家、文风一致性检查专家检查本章",
    "@去 aI味专家 @文风一致性检查专家 看看这段。",
    "请两位专家分别检查去AI味和文风一致性。",
])
def test_invite_two_prose_reviewers_without_mistaking_consistency_for_continuity(request_text):
    from backend.agent_creative_team import choose_team

    members = choose_team({"mode": "auto"}, request_text, [], [], "")
    assert [m["subagent_type"] for m in members] == ["expert_deai", "expert_style_consistency"]
    assert "套话" in members[0]["focus"] and "样章" in members[1]["focus"]


def test_prose_invitation_requires_author_intent_and_is_unambiguous():
    from backend.agent_creative_team import choose_team

    for prompt in ("看看文风，有点 AI 味。", "不要请去 AI 味专家检查。", "别让文风一致性检查专家来看。",
                   "他说「@去 AI 味专家 来看看」。", "只要主执笔检查这段的 AI 味。"):
        assert not choose_team({"mode": "auto"}, prompt, [], [], "")
    with pytest.raises(ValueError, match="同名"):
        choose_team({"mode": "auto"}, "@去AI味专家 看看。", [{"name": "去 AI 味专家", "agent_id": "other"}], [], "")
    with pytest.raises(ValueError, match="推演"):
        choose_team({"mode": "selected", "independent_branches": True,
                     "subagent_types": ["expert_deai"]}, "看看。", [], [], "")
    assert len(choose_team({"mode": "selected", "subagent_types": ["expert_deai"]},
                           "请去AI味专家看看。", [], [], "")) == 1


@pytest.mark.parametrize("manual", [True, False])
def test_selected_prose_reviewers_receive_the_selection_and_verified_chapter_refs(tmp_path, manual):
    sample = chapter_ref(tmp_path)
    quote = "先把信塞回去。再念那句「请@另一个助手 来看」。"
    team = {"mode": "selected", "subagent_types": ["expert_deai", "expert_style_consistency"]}
    question = "@第二章 夜航记 是样章，请检查选段。"
    if not manual:
        team = {"mode": "auto"}
        question = "请去AI味专家和文风一致性检查专家一起看。" + question
    turn, rows, scripts = service_run(
        tmp_path, team, text=question, chapter=True, quotes=[{"text": quote, "path": "晚饭.md"}],
        references=[sample], child_outputs=["建议删掉末句。", "对照前文，称谓一致。"],
    )
    assert turn["status"] == "succeeded", turn["context"].get("creative_team_result")
    assert len(rows) == 2 and len(scripts) == 3
    for row in rows:
        assert row["options"]["builtin_expert"] and row["profile"] == "readonly-analysis"
        assert set(row["tools"]) == {"read_chapter", "list_story_chapters"}
        assert row["status"] == "succeeded"
    for script in scripts[1:]:
        text = str(script.calls[0])
        assert quote in text and "quoted-passages" in text and sample["source_id"].split(":")[1] in text
        assert "本轮蓝图" not in text and "从人物的意愿和动作入手" not in text
    assert "建议删掉末句。" in str(scripts[0].calls[-1])
    assert "对照前文，称谓一致。" in str(scripts[0].calls[-1])
    assert (tmp_path / "晚饭.md").read_text(encoding="utf-8") == "父亲递来饭碗。"


@pytest.mark.parametrize("prompt", [
    "请文风一致性检查专家对照第二章。", "@文风一致性检查专家看看第三章。",
    "请文风一致性检查专家以第二章为样章，核对本章。",
])
def test_direct_prose_invitation_with_no_space_before_instruction(prompt):
    from backend.agent_creative_team import choose_team

    team = choose_team({"mode": "auto"}, prompt, [], [], "")
    assert [m["subagent_type"] for m in team] == ["expert_style_consistency"]


def test_prose_domains_follow_custom_priority_and_explicit_selection():
    from backend.agent_creative_team import choose_team

    request = "两位专家看一下文风一致性和AI味。"
    agent = {"name": "校读", "agent_id": "prose", "specialties": ["去AI味"]}
    team = choose_team({"mode": "auto"}, request, [agent], [], "")
    assert team[0]["custom_agent_id"] == "prose" and team[1]["subagent_type"] == "expert_style_consistency"
    team = choose_team({"mode": "selected", "subagent_types": ["expert_style_consistency"]},
                       request, [], [], "")
    assert [m["subagent_type"] for m in team] == ["expert_style_consistency", "expert_deai"]


def test_selected_prose_review_describes_its_activity_and_keeps_edits_out_of_other_roles(tmp_path):
    activity = []
    quote = "没有保存的九盏油灯。"

    def observe(service, store, sid):
        emit = service._emit_child_progress

        def capture(project, row, **kwargs):
            activity.append((row["options"]["role"], kwargs.get("activity")))
            return emit(project, row, **kwargs)

        service._emit_child_progress = capture

    turn, rows, scripts = service_run(
        tmp_path, {"mode": "selected", "custom_agent_ids": ["guest"], "subagent_types": ["expert_deai"]},
        agents=[{"agent_id": "guest", "name": "灯下", "allowed_tools": ["read_chapter"]}],
        chapter=True, quotes=[{"text": quote}], setup=observe, text="各看一个问题。",
    )
    assert turn["status"] == "succeeded" and len(rows) == 2
    assert ("去 AI 味专家", "正在审读正文") in activity
    assert sum(quote in str(script.calls[0]) for script in scripts[1:]) == 1


def test_negated_prose_invite_does_not_fall_back_to_the_excluded_reviewer():
    from backend.agent_creative_team import choose_team

    members = choose_team({"mode": "auto"}, "不要请去 AI 味专家，请两位助手看看人物和悬疑。", [], [], "")
    assert len(members) == 2
    assert not any(member["subagent_type"] == "expert_deai" for member in members)
