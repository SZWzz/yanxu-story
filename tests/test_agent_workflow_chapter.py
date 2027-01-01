"""Read-only chapter guidance backed by real chapter, blueprint and plot services."""
from __future__ import annotations

from dataclasses import replace
import json

import pytest

from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.story_documents import content_fingerprint
from backend.story_plot import PlotService
from backend.story_state import StoryStateError, StoryStateStore
from test_plot_draft_candidate import plotted as plotted
from test_story_plot import blueprint, graph_content


@pytest.fixture
def ctx(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")
    (tmp_path / "1.md").write_text("# 渡口\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="1.md", title="渡口")["id"]
    agent = AgentStore(store)
    session = agent.create_session(chapter_id=chapter)["id"]
    return AgentToolContext(
        project_id="alpha", session_id=session, turn_id="t", run_id="r", attempt_id="a",
        store=store, agent_store=agent, notes_root=tmp_path,
        context_snapshot={
            "scope": "author", "chapter_id": chapter, "_intent_source": "author", "_intent_task": "chat",
            "_intent_policy_version": 1, "_creative_workflow_version": 1,
            "_creation_request": {
                "instance": store.get_project(create_if_missing=False)["onboarding_instance"],
                "version": 0, "chapter_id": chapter,
            },
        },
    )


def _chapter(ctx):
    return ctx.context_snapshot["chapter_id"]


def _progress(ctx):
    from backend.agent_workflow_chapter import chapter_progress

    return chapter_progress(ctx.store, ctx.notes_root, ctx.session_id, _chapter(ctx))


def _guide(ctx):
    progress = _progress(ctx)
    return {
        "project_id": ctx.project_id, "instance": ctx.context_snapshot["_creation_request"]["instance"],
        "chapter": {"id": _chapter(ctx), "progress": progress},
    }


def _prepare(ctx, workflow="chapter_planning", guide=None):
    from backend.agent_workflow_chapter import prepare_workflow_chapter

    return prepare_workflow_chapter(ctx, guide or _guide(ctx), workflow)


def _plot(ctx, *, session=None, content=None):
    return PlotService(ctx.store, ctx.notes_root).create(
        chapter_id=_chapter(ctx), session_id=session or ctx.session_id, operation_id="make",
        content=content or graph_content(),
    )


def _confirm(ctx, graph):
    return PlotService(ctx.store, ctx.notes_root).confirm(
        graph["id"], operation_id="approve", session_id=ctx.session_id,
        expected_revision=graph["revision"], route_id=graph["selected_route_id"], mode="new",
    )


def test_planning_an_empty_successor_reads_only_the_visible_saved_ending(ctx):
    first = ctx.notes_root / "1.md"
    first.write_text("旧开头" + "潮" * 1300 + "日期是明天。", encoding="utf-8")
    (ctx.notes_root / "2.md").write_text("", encoding="utf-8")
    second = ctx.store.create_chapter(note_path="2.md", title="拆信")["id"]
    request = dict(ctx.context_snapshot["_creation_request"], chapter_id=second, chapter_steps=1, action="lookup")
    new = replace(ctx, context_snapshot=dict(ctx.context_snapshot, chapter_id=second, _creation_request=request,
                                             _workflow_context_version=1))
    facts = _prepare(new)
    assert facts["predecessor"]["ending"].endswith("日期是明天。")
    assert facts["predecessor"]["truncated"] and "旧开头" not in str(facts)
    assert facts["predecessor"]["chapter_id"] == _chapter(ctx)
    assert len(json.dumps(facts, ensure_ascii=False)) <= 3400
    assert "predecessor" not in _prepare(new, "consistency_review")
    assert "predecessor" not in _prepare(replace(new, context_snapshot={**new.context_snapshot,
                                                                       "_workflow_context_version": None}))
    first.write_text("另外的结尾。", encoding="utf-8")
    updated = _prepare(new)["predecessor"]
    assert updated["ending"] == "另外的结尾。"
    assert updated["fingerprint"] != facts["predecessor"]["fingerprint"]
    first.unlink()
    assert "predecessor" not in _prepare(new)


def test_only_verified_current_confirmation_advances_to_drafting(ctx):
    start = _progress(ctx)
    assert start["step"] == "plan_chapter"
    assert start["body"]["state"] == "empty"
    assert start["version"] == 1
    assert _prepare(ctx)["missing"]
    blueprint(ctx.store, _chapter(ctx))
    adopted = _progress(ctx)
    assert adopted["step"] == "plan_plot"
    assert adopted["blueprint_revision_id"]
    assert _prepare(ctx, "plot_orchestration")["blueprint"]["purpose"] == "找妹妹"
    graph = _plot(ctx)
    unconfirmed = _guide(ctx)
    assert unconfirmed["chapter"]["progress"]["step"] == "review_plot"
    assert not unconfirmed["chapter"]["progress"]["plot"]["confirmed"]
    confirmed = _confirm(ctx, graph)
    with pytest.raises(StoryStateError):
        _prepare(ctx, "chapter_drafting", unconfirmed)
    with ctx.store.transaction() as db:
        writes = db.total_changes
        ready = _progress(ctx)
        result = _prepare(ctx, "chapter_drafting")
        assert db.total_changes == writes
    assert ready["step"] == "draft_chapter" and ready["plot"]["confirmed"]
    assert len({p["fingerprint"] for p in (start, adopted, ready)}) == 3
    assert confirmed["confirmation_id"] not in str([ready, result])
    assert result["plot"]["route"]["nodes"] == ["船册", "拦船", "查到地址"]
    with ctx.store.transaction() as db:
        db.execute("UPDATE story_plot_confirmations SET binding_hash='broken' WHERE project_id=?", (ctx.project_id,))
    broken = _progress(ctx)
    assert broken["step"] == "review_plot"
    assert not broken["plot"]["confirmed"]
    assert broken["fingerprint"] != ready["fingerprint"]


def test_proposals_are_neither_adoption_nor_cross_session_evidence(ctx):
    service = ctx.store.blueprint_service()
    current = service.current("chapter:" + _chapter(ctx))
    draft = service.stage_proposal(
        target_snapshot=current["target_ref"],
        content={"kind": "chapter", "purpose": "尚未接受", "author_notes": "SECRET"},
        source={"kind": "agent_tool_call", "session_id": ctx.session_id},
        operation_id="offer",
    )["proposal"]
    assert _progress(ctx)["step"] == "review_chapter"
    assert "SECRET" not in str(_prepare(ctx))
    other = replace(ctx, session_id=ctx.agent_store.create_session(chapter_id=_chapter(ctx))["id"])
    assert _progress(other)["step"] == "plan_chapter"
    assert draft["id"] not in str(_prepare(other))


def test_manual_blueprint_is_review_only(ctx):
    service = ctx.store.blueprint_service()
    key = "chapter:" + _chapter(ctx)
    current = service.current(key)
    service.save_draft(
        scope_key=key, content={"kind": "chapter", "purpose": "PRIVATE-UNFINISHED"},
        base_content_hash=current["content_hash"], base_adopted_revision_id=None,
        base_book_revision_id=None, operation_id="manual",
    )
    progress = _progress(ctx)
    assert progress["step"] == "review_chapter"
    assert progress["pending_blueprint"] == "editing"
    prepared = _prepare(ctx)
    assert "blueprint_review" in prepared["missing"] and "adopted_blueprint" in prepared["missing"]
    assert "PRIVATE-UNFINISHED" not in str([progress, prepared])


@pytest.mark.parametrize("long_action", [False, True])
def test_review_pairs_selected_actions_and_outcomes_in_route_order(ctx, long_action):
    blueprint(ctx.store, _chapter(ctx))
    graph = graph_content()
    action = "对照票号" + ('"\\' * 1500 if long_action else "")
    graph["nodes"][0].update(action=action, outcome="发现重票", notes="PRIVATE-NOTE")
    graph["nodes"][2].update(action="追问船夫", outcome="得到住址")
    graph["nodes"].reverse()
    graph["routes"].append({"id": "alt", "title": "另一条线", "node_ids": ["alt"]})
    graph["nodes"].append({"id": "alt", "title": "改道", "action": "PRIVATE-ACT", "outcome": "PRIVATE-END"})
    _plot(ctx, content=graph)
    evidence = _prepare(ctx, "consistency_review")
    route = evidence["plot"]["route"]
    assert route["nodes"] == ["船册", "拦船", "查到地址"]
    assert route["beats"][0]["action"].startswith("对照票号")
    assert route["beats"][0]["outcome"] == "发现重票"
    assert route["beats"][1:] == [{}, {"action": "追问船夫", "outcome": "得到住址"}]
    assert route["truncated"] is long_action
    assert "PRIVATE" not in str(evidence)
    assert len(json.dumps(evidence, ensure_ascii=False)) <= 3400


def test_only_the_selected_route_is_evidence_and_large_plans_are_bounded(ctx):
    service = ctx.store.blueprint_service()
    current = service.current("chapter:" + _chapter(ctx))
    large = "风" * 1000
    proposal = service.stage_proposal(
        target_snapshot=current["target_ref"], operation_id="offer",
        content={
            "kind": "chapter", "title": "渡口", "purpose": large, "direction": large, "conflict_and_emotion": large,
            "goals": [{"id": "a", "text": large}], "outline": [{"id": "b", "text": large}],
            "summary": large[:480], "author_notes": "PRIVATE-AUTHOR",
        },
        source={"kind": "agent_tool_call", "session_id": ctx.session_id},
    )["proposal"]
    service.adopt(
        draft_id=proposal["id"], expected_draft_revision=proposal["revision"],
        expected_current_hash=current["content_hash"], expected_adopted_revision_id=None,
        operation_id="adoption",
    )
    (ctx.notes_root / "1.md").write_text("序" + large * 6 + "终", encoding="utf-8")
    graph = graph_content()
    graph["routes"].append({"id": "unused", "title": "PRIVATE-ALT", "node_ids": ["unused"]})
    graph["nodes"].append({"id": "unused", "title": "PRIVATE-NODE"})
    for i in range(10):
        graph["nodes"].append({"id": "x" + str(i), "title": large, "action": large, "outcome": large})
        graph["routes"][0]["node_ids"].append("x" + str(i))
    _plot(ctx, content=graph)
    prepared = _prepare(ctx, "consistency_review")
    assert prepared["blueprint"]["truncated"] and prepared["plot"]["route"]["truncated"]
    assert prepared["plot"]["route"]["beats"][3]["outcome"].startswith("风")
    assert prepared["body"]["opening"].startswith("序")
    assert prepared["body"]["ending"].endswith("终")
    assert "PRIVATE" not in str(prepared)
    assert len(json.dumps(prepared, ensure_ascii=False)) <= 3400


def test_plot_referencing_hidden_entities_is_unavailable(ctx):
    hidden = ctx.store.create_entity(kind="generic", name="HIDDEN")
    blueprint(ctx.store, _chapter(ctx))
    content = graph_content()
    content["nodes"][0]["actor_ids"] = [hidden["id"]]
    graph = _plot(ctx, content=content)
    progress = _progress(ctx)
    assert progress["step"] == "review_plot"
    assert progress["plot"] == {"status": "unavailable", "confirmed": False}
    result = _prepare(ctx, "plot_orchestration")
    assert "plot_unavailable" in result["missing"]
    assert all(key not in str(result) for key in (hidden["id"], graph["id"], "船册"))


def test_draft_ready_is_not_an_applied_manuscript(ctx):
    blueprint(ctx.store, _chapter(ctx))
    graph = _confirm(ctx, _plot(ctx))
    plots = PlotService(ctx.store, ctx.notes_root)
    plots.transition(graph["id"], graph["confirmation_id"], "draft_ready", artifact_id="candidate-secret")
    progress = _progress(ctx)
    assert progress["step"] == "review_consistency"
    assert progress["body"]["state"] == "empty"
    result = _prepare(ctx, "consistency_review")
    assert "draft_not_applied" in result["missing"]
    assert "draft_unavailable" in result["missing"]
    assert "candidate-secret" not in str(result)
    assert "opening" not in result["body"]


def test_applied_route_does_not_tell_reviewer_the_author_never_confirmed(ctx):
    blueprint(ctx.store, _chapter(ctx))
    graph = _confirm(ctx, _plot(ctx))
    plots = PlotService(ctx.store, ctx.notes_root)
    for status in ("draft_ready", "applied"):
        plots.transition(graph["id"], graph["confirmation_id"], status, artifact_id="saved")
    (ctx.notes_root / "1.md").write_text("她递出信封。", encoding="utf-8")
    result = _prepare(ctx, "consistency_review")
    assert result["plot"]["status"] == "applied" and result["plot"]["route"]["nodes"]
    assert "confirmed" not in result["plot"]
    assert "plot_confirmation" not in result["missing"]
    assert result["body"]["state"] == "present"


def test_current_staged_plot_artifact_is_separate_and_checked_again(plotted):
    host, plots, graph, script, docs, _ = plotted
    store = docs.store
    session = graph["session_id"]
    chapter = graph["chapter_id"]
    ctx = AgentToolContext(
        project_id="alpha", session_id=session, turn_id="t", run_id="r", attempt_id="a",
        store=store, agent_store=host._store("alpha"), notes_root=docs.notes_root,
        context_snapshot={
            "scope": "author", "chapter_id": chapter, "_intent_source": "author", "_intent_task": "chat",
            "_intent_policy_version": 1, "_creative_workflow_version": 1,
            "_creation_request": {
                "instance": store.get_project(create_if_missing=False)["onboarding_instance"],
                "version": 0, "chapter_id": chapter,
            },
        },
    )
    guide = _guide(ctx)
    result = _prepare(ctx, "consistency_review", guide)
    assert result["draft"]["state"] == "staged"
    assert result["draft"]["opening"].startswith("她看")
    assert result["body"]["opening"].startswith("渡船")
    assert "她看" not in str(guide)
    assert "draft_not_applied" in result["missing"]
    assert len(script.calls) == 1
    with ctx.agent_store._connect() as db:
        db.execute("UPDATE agent_v2_artifacts SET content_text='TAMPERED' WHERE artifact_id=?", (graph["artifact_id"],))
    with pytest.raises(StoryStateError):
        _prepare(ctx, "consistency_review", guide)
    changed = _prepare(ctx, "consistency_review")
    assert "TAMPERED" not in str(changed)
    assert "draft_unavailable" in changed["missing"]
    assert plots.get(graph["id"])["status"] == "draft_ready"
    with ctx.agent_store._connect() as db:
        db.execute("UPDATE agent_v2_artifacts SET status='discarded' WHERE artifact_id=?", (graph["artifact_id"],))
    after = _prepare(ctx, "consistency_review")
    assert after["plot"]["status"] == "review" and not after["plot"]["confirmed"]
    assert not after.get("draft")


def test_body_is_bound_to_current_bytes_and_never_returns_full_chapter(ctx):
    blueprint(ctx.store, _chapter(ctx))
    _confirm(ctx, _plot(ctx))
    old = _guide(ctx)
    note = ctx.notes_root / "1.md"
    text = "天将明。" + "\x01" * 1000 + "SECRET_MIDDLE" + "雨" * 4000 + "天已黑。"
    note.write_text(text, encoding="utf-8")
    with pytest.raises(StoryStateError):
        _prepare(ctx, "consistency_review", old)
    progress = _progress(ctx)
    assert progress["step"] == "review_consistency"
    assert progress["body"]["state"] == "present"
    assert progress["body"]["fingerprint"] == content_fingerprint(text)
    assert progress["plot"]["status"] == "stale" and not progress["plot"]["confirmed"]
    result = _prepare(ctx, "consistency_review")
    assert result["body"]["opening"].startswith("天将明。")
    assert result["body"]["ending"].endswith("天已黑。")
    assert result["body"]["truncated"]
    assert "SECRET_MIDDLE" not in str(result)
    assert "plot_stale" in result["missing"]
    assert len(json.dumps(result, ensure_ascii=False)) <= 3400
    note.write_text("小舟靠岸。", encoding="utf-8")
    short = _prepare(ctx, "consistency_review")["body"]
    assert short["opening"] + short["ending"] != "小舟靠岸。"
    note.unlink()
    assert _progress(ctx)["body"]["state"] == "unavailable"
    assert "body_unavailable" in _prepare(ctx)["missing"]


def test_other_sessions_plot_only_suggests_returning_to_that_session(ctx):
    blueprint(ctx.store, _chapter(ctx))
    graph = _confirm(ctx, _plot(ctx))
    other = replace(ctx, session_id=ctx.agent_store.create_session(chapter_id=_chapter(ctx))["id"])
    progress = _progress(other)
    assert progress["step"] == "review_plot"
    assert progress["plot"] == {"status": "other_session", "confirmed": False}
    output = str([progress, _prepare(other, "plot_orchestration")])
    for value in (graph["id"], graph["confirmation_id"], ctx.session_id, "船册"):
        assert value not in output


@pytest.mark.parametrize("field", ["allowed_tool_names", "deployable_tool_names"])
@pytest.mark.parametrize("missing", ["read_chapter", "read_blueprint", "read_plot_graph"])
def test_read_ceilings_apply_even_when_the_workflow_itself_is_offered(ctx, field, missing):
    blueprint(ctx.store, _chapter(ctx))
    _plot(ctx)
    names = {"creative_workflow", "read_chapter", "read_blueprint", "read_plot_graph"}
    with pytest.raises(StoryStateError):
        _prepare(replace(ctx, **{field: names - {missing}}), "plot_orchestration")
    assert _prepare(replace(ctx, available_tool_names={"creative_workflow"}), "plot_orchestration")["plot"]


def test_only_permitted_live_project_and_chapter_bindings(ctx):
    guide = _guide(ctx)
    for bad in (
        replace(ctx, project_id="other"),
        replace(ctx, session_id="unknown"),
        replace(ctx, context_snapshot=ctx.context_snapshot | {"scope": "reader"}),
        replace(ctx, context_snapshot=ctx.context_snapshot | {"chapter_id": "wrong"}),
        replace(ctx, session_id=ctx.agent_store.create_session()["id"]),
    ):
        with pytest.raises(StoryStateError):
            _prepare(bad, guide=guide)
    with pytest.raises(StoryStateError):
        _prepare(ctx, guide=guide | {"instance": "wrong"})
    with pytest.raises(StoryStateError):
        _prepare(ctx, "book_creation")


def test_transient_lookup_must_be_bound_both_at_admission_and_in_the_snapshot(ctx):
    unbound = replace(ctx, session_id=ctx.agent_store.create_session()["id"])
    snap = unbound.context_snapshot
    request = {**snap["_creation_request"], "action": "lookup", "chapter_steps": 1}
    turn = replace(unbound, context_snapshot={**snap, "_creation_request": request})
    assert _prepare(turn)["chapter_id"] == _chapter(ctx)
    for modified in (
        turn.context_snapshot | {"chapter_id": None},
        snap | {"_creation_request": {**request, "chapter_id": None}},
        snap | {"_creation_request": {**request, "chapter_steps": None}},
        snap | {"_creation_request": {**request, "action": "start"}},
    ):
        with pytest.raises(StoryStateError):
            _prepare(replace(turn, context_snapshot=modified), guide=_guide(turn))


def test_chapter_status_waits_for_evidence_before_requesting_more_tools(ctx):
    from backend.story_creation_guidance import _workflow_instructions

    request = {**ctx.context_snapshot["_creation_request"], "action": "read", "chapter_steps": 1}
    snap = {**ctx.context_snapshot, "_creation_request": request}
    legacy = _workflow_instructions(snap)
    assert "只问状态用 inspect" in legacy
    current = _workflow_instructions({**snap, "_workflow_context_version": 1})
    assert "先单独调用 creative_workflow" in current and "只问状态用 inspect" not in current
    assert "body" in current and "draft" in current and "作者决定是否应用" in current


@pytest.mark.asyncio
async def test_routed_author_report_can_read_current_plot_and_bound_note_in_one_call(ctx):
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import build_story_tool_registry
    from backend.story_creation_guidance import bind_creation_intent, creative_workflow, settle_creation_request

    blueprint(ctx.store, _chapter(ctx))
    (ctx.notes_root / "1.md").write_text("渡船离岸。翻开册子时，发现船票已被撕碎。", encoding="utf-8")
    graph = _plot(ctx)
    prompt = "检查这一章的逻辑和剧情衔接。"
    snap = {"scope": "author", "chapter_id": _chapter(ctx), "workflow": "continuity_check"}
    bind_creation_intent(ctx.store, ctx.session_id, prompt, snap)
    snap["_creation_guidance"] = settle_creation_request(
        ctx.store, ctx.notes_root, ctx.session_id, ctx.turn_id, snap["_creation_request"],
    )
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, manifest = await harness._prepare_exposure(replace(ctx, context_snapshot=snap), prompt)
    assert "creative_workflow" in manifest.initial_tool_names
    result = creative_workflow(exposed, "prepare", "consistency_review")
    assert result["step"] == "review_consistency"
    evidence = result["evidence"]
    assert evidence["plot"]["graph_id"] == graph["id"]
    assert not evidence["plot"]["confirmed"]
    assert evidence["plot"]["route"]["nodes"][0] == "船册"
    assert evidence["body"]["opening"].startswith("渡船离岸")
    assert evidence["blueprint"]["purpose"] == "找妹妹"
