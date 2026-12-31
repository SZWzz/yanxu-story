"""P8. One versioned boundary across a real plan, read, audit, edit and confirmed draft."""

import asyncio
from dataclasses import replace
import json

import pytest

from backend import agent_plot_audit as audit
from backend import agent_plot_flow as flow
from backend.agent_harness import instructions_for
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.story_plot import PlotService
from backend.story_plot_audit_rules import auto_repair, review_prompt
from backend.story_plot_batch import PlotBatchService
from backend.story_state import StoryStateStore
from test_agent_plot_tools import invoke
from test_plot_agent_planning import PlotStream
from test_story_plot import blueprint, confirm, graph_content


@pytest.fixture()
def serial(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    ids = []
    for n, body in enumerate(("旧正文靠岸", ""), 1):
        path = f"{n}.md"
        (tmp_path / path).write_text(body, encoding="utf-8")
        chapter = store.create_chapter(note_path=path, title=f"第{n}章")["id"]
        ids.append(chapter)
        blueprint(store, chapter)
    plots = PlotService(store, tmp_path)
    stream = PlotStream(ids[1], plots, True)
    host = AgentService(lambda _: store, lambda _: tmp_path, stream_fn_factory=lambda **_: stream)
    sid = host.create_session("alpha", chapter_id=ids[1], context={"scope": "author"})["id"]
    PlotBatchService(plots).create(session_id=sid, operation_id="batch", chapter_ids=ids, mode="continuous")
    first = plots.create(chapter_id=ids[0], session_id=sid, operation_id="1", content=graph_content())
    cid = confirm(plots, first, session_id=sid)["confirmation_id"]
    plots.transition(first["id"], cid, "draft_ready", artifact_id="draft")
    draft = {
        "artifact_id": "draft",
        "version": 9,
        "content": "临时候选船已离港",
        "chapter_id": ids[0],
        "kind": "unapplied_draft",
    }
    monkeypatch.setattr(PlotBatchService, "_candidate", lambda self, g: dict(draft) if g["id"] == first["id"] else None)
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=sid,
        turn_id="t",
        run_id="r",
        attempt_id="a",
        store=store,
        notes_root=tmp_path,
        available_tool_names=frozenset({"read_blueprint", "read_chapter"}),
        context_snapshot={"scope": "author", "chapter_id": ids[1], "_plot_phase": "plan"},
    )
    return host, plots, ctx, draft, stream


def test_planning_stream_and_blueprint_share_provisional_source(serial):
    host, plots, ctx, draft, stream = serial
    sid = ctx.session_id

    async def plan():
        prompt = "续写本章"
        context = {"scope": "author", "workflow": "continue_chapter", "query": prompt}
        preview = host.preview_context("alpha", sid, context=context)
        context.update(context_preparation_id=preview["preparation_id"], context_fingerprint=preview["fingerprint"])
        await host.submit_message("alpha", sid, request_id="plan", content=prompt, context=context)
        for _ in range(600):
            turns = host.timeline("alpha", sid)["turns"]
            if turns and turns[-1]["status"] not in ("queued", "running"):
                await host.shutdown()
                return turns[-1]
            await asyncio.sleep(0.01)
        pytest.fail("planning did not settle")

    turn = asyncio.run(plan())
    assert turn["status"] == "succeeded", host._store("alpha").list_events(sid)[-3:]
    assert "临时候选船已离港" in str(stream.calls[0])
    assert "按作者选定的 workflow_source" not in str(stream.calls[0])
    assert "不能作为已发生事实" in str(stream.calls[0])
    assert "临时候选船已离港" in str(stream.calls[1].messages)
    second = plots.get(plots.list_graphs(ctx.context_snapshot["chapter_id"])[0]["id"])
    assert plots.batch_handoff(second["id"]) == draft


def test_read_edit_review_draft_share_version_and_never_promote_candidate(serial):
    host, plots, ctx, draft, _ = serial
    chapter = ctx.context_snapshot["chapter_id"]
    graph = plots.create(chapter_id=chapter, session_id=ctx.session_id, operation_id="2", content=graph_content())
    audit_evidence = audit._evidence(ctx, plots, graph)
    assert "旧正文靠岸" not in str(audit_evidence)
    boundary = audit_evidence["predecessor_handoff"]
    assert boundary["source_kind"] == "candidate" and boundary["source_revision"] == "9"
    assert boundary["excerpt"] == draft["content"] and "candidate" not in boundary
    plan = flow.bind_handoff(ctx)
    response = invoke("read_blueprint", plan, {"scope_key": f"chapter:{chapter}"})
    assert response["predecessor_handoff"] == boundary
    for phase in ("edit", "draft"):
        snap = dict(ctx.context_snapshot, _plot_phase=phase, _plot_graph_id=graph["id"], _plot_revision=1)
        if phase == "draft":
            snap["_plot_confirmation_id"] = confirm(plots, graph, operation_id="second-yes", session_id=ctx.session_id)[
                "confirmation_id"
            ]
        flow.prepare_plot(host, "alpha", ctx.session_id, snap)
        bound = flow.bind_handoff(replace(ctx, context_snapshot=snap))
        flow.verify_request_scope(bound)
        evidence = json.loads(bound.context_snapshot["_plot_instruction"])
        assert evidence["predecessor_handoff"] == boundary
        assert "不能作为已发生事实" in instructions_for(bound)
        if phase == "draft":
            assert evidence["unapplied_predecessor"] == draft


def test_changed_candidate_during_planning_never_dispatched_or_staged(serial):
    host, plots, ctx, draft, _ = serial
    plan = flow.bind_handoff(ctx)
    draft.update(version=10, content="新版停留港口")

    async def forbidden_send():
        pytest.fail("stale request reached provider")

    with pytest.raises(AgentConflict):
        asyncio.run(flow.checked_stream(host, plan, forbidden_send)())
    with pytest.raises(ToolRejected):
        invoke("stage_plot_graph", plan, {"content": graph_content()})
    assert not plots.list_graphs(ctx.context_snapshot["chapter_id"])


def test_candidate_never_leaks_to_restricted_parent_or_reviewer(serial):
    _, plots, ctx, _, _ = serial
    restricted = replace(ctx, available_tool_names=frozenset({"read_blueprint"}))
    with pytest.raises(AgentConflict):
        flow.bind_handoff(restricted)
    graph = plots.create(
        chapter_id=ctx.context_snapshot["chapter_id"],
        session_id=ctx.session_id,
        operation_id="2",
        content=graph_content(),
    )
    with pytest.raises(AgentConflict):
        audit._evidence(restricted, plots, graph)


def test_intentional_jump_advice_stays_advisory_even_on_agent_scene():
    graph = {**graph_content(), "revision": 1}
    graph["nodes"][0].update(intentional_jump=True, modified_by="agent")
    evidence = {
        "predecessor_handoff": {
            "source_kind": "candidate",
            "source_revision": "9",
            "intentional_jump": True,
            "excerpt": "远" * 1200 + "船已离港",
        },
        "blueprint": {"notes": "补充" * 4000},
    }
    roles = ["logic", "continuity", "pacing"]
    for role, key in zip(roles, ("开场", "认知", "悬念")):
        prompt = review_prompt(graph, ["n1"], role, roles, evidence)
        assert all(k in prompt for k in ("有意跳跃", "待审稿", key, "船已离港"))
        assert len(prompt) <= 16_000
    issue = {"node_id": "n1", "severity": "high", "patch": {"action": "取消跳跃"}}
    assert auto_repair(graph, [issue], ["n1"]) is None
    del graph["nodes"][0]["intentional_jump"]
    graph["source"] = {"blueprint": {"continuity": {"transition_mode": "flashback"}}}
    assert auto_repair(graph, [issue], ["n1"]) is None


@pytest.mark.parametrize("body", ["", " \n", None])
def test_empty_chapter_is_valid_for_plot_only_if_the_manuscript_is_readable(tmp_path, body):
    host_store = StoryStateStore(tmp_path, project_id="alpha")
    host_store.create_project(project_id="alpha", name="甲")
    if body is not None:
        (tmp_path / "2.md").write_text(body, encoding="utf-8")
    chapter = host_store.create_chapter(note_path="2.md", title="第二章")["id"]
    blueprint(host_store, chapter)
    host = AgentService(lambda _: host_store, lambda _: tmp_path)
    sid = host.create_session("alpha", chapter_id=chapter, context={"scope": "author"})["id"]
    context = {"scope": "author", "workflow": "continue_chapter", "query": "编排本章剧情图"}
    preview = host.preview_context("alpha", sid, context=context)
    assert any(item["kind"].startswith("required_") for item in preview["coverage_gaps"]) is (body is None)
    if body is not None:
        assert "本章尚无正文" in str(preview["manifest"])


def test_large_review_keeps_boundary_identity_and_end_even_when_other_sources_are_excerpted():
    graph = {**graph_content(), "revision": 1}
    boundary = {
        "source_kind": "settlement",
        "source_revision": "snapshot-5",
        "intentional_jump": True,
        "excerpt": "队伍前进" * 295 + "被困在桥下",
        "new_facts": ["风雪" * 1500],
        "exit_state": {"location": "长桥", "open_threads": ["河灯去哪了"]},
    }
    data = {
        "predecessor_handoff": boundary,
        "blueprint": "蓝图" * 5000,
        "selected_outline": "作者选择的提纲" * 1000,
        "chapter_end": "旧章" * 600,
    }
    prompt = review_prompt(graph, ["n1"], "logic", ["logic"], data)
    assert len(prompt) <= 16_000
    item = json.loads(prompt.splitlines()[-1])["evidence"]["predecessor_handoff"]
    assert item["source_kind"] == "settlement" and item["source_revision"] == "snapshot-5"
    assert item["intentional_jump"] and item["excerpt"].endswith("被困在桥下")
    assert "长桥" in str(item) and "河灯去哪了" in str(item)


def test_active_settlement_and_replacement_are_distinct_and_exclusions_are_respected(serial):
    from backend.story_continuity_service import ChapterSettlementService

    _, plots, ctx, draft, _ = serial
    # A different session can only use the applied manuscript and a valid settlement.
    other = replace(ctx, session_id="outside-queue")
    sid = ChapterSettlementService(plots.store, plots.documents.notes_root).save_author_settlement(
        draft["chapter_id"],
        {"actual_exit_state": {"location": "岸上候车室"}, "new_facts": ["等待列车"]},
    )["id"]
    live = flow.bind_handoff(other)
    assert sid in str(live.context_snapshot) and "等待列车" in str(live.context_snapshot)
    assert draft["content"] not in str(live.context_snapshot)
    (ctx.notes_root / "1.md").write_text("列车已经开走。", encoding="utf-8")
    fresh = flow.bind_handoff(other)
    assert "等待列车" not in str(fresh.context_snapshot)
    handoff = invoke("read_blueprint", fresh, {"scope_key": "chapter:" + ctx.context_snapshot["chapter_id"]})
    assert handoff["predecessor_handoff"]["source_kind"] == "document"
    assert "岸上候车室" not in str(handoff)
    assert "列车已经开走" in str(handoff)
    for deny in ["chapter:" + draft["chapter_id"], "note:1.md"]:
        blocked = replace(other, context_snapshot=dict(other.context_snapshot, excluded_source_ids=[deny]))
        bound = flow.bind_handoff(blocked)
        assert "列车已经开走" not in str(bound.context_snapshot)
        data = invoke("read_blueprint", bound, {"scope_key": "chapter:" + ctx.context_snapshot["chapter_id"]})
        assert not data["predecessor_handoff"]


def test_full_mode_can_only_suggest_when_the_source_is_a_provisional_chapter(serial, monkeypatch):
    host, plots, ctx, draft, _ = serial
    chapter = ctx.context_snapshot["chapter_id"]
    host.update_authorization_mode("alpha", ctx.session_id, "full")
    store = host._store("alpha")
    parent = store.create_turn(ctx.session_id, request_id="new", prompt="编排本章", context=ctx.context_snapshot)
    store.update_turn(parent["id"], status="succeeded")
    plots.audit_mode = "full"
    g = plots.create(
        chapter_id=chapter,
        session_id=ctx.session_id,
        operation_id="2",
        content=graph_content(),
        origin_turn_id=parent["id"],
        building=True,
    )
    g = plots.stage(g["id"], expected_revision=1, operation_id="finish", complete=True, content=graph_content())
    sent = []

    async def child(*args):
        sent.append(args[-1])
        return {
            "status": "completed",
            "text": json.dumps(
                {
                    "issues": [
                        {
                            "node_id": "n1",
                            "severity": "high",
                            "message": "与船的位置不符",
                            "suggestion": "将场景改到船上",
                            "patch": {"location": "渡船上"},
                        }
                    ]
                }
            ),
        }

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", g["audit_id"]))
    assert sent and all(draft["content"] in prompt and "旧正文靠岸" not in prompt for prompt in sent)
    assert plots.get(g["id"])["revision"] == g["revision"]
    assert plots.audits.report(g["id"])["issues"][0]["patch"]["location"] == "渡船上"


def test_plot_navigation_to_an_empty_chapter_can_start_without_a_preset(serial):
    host, _, ctx, _, _ = serial
    preview = host.preview_context("alpha", ctx.session_id, context={"scope": "author", "query": "续写本章"})
    assert not any(item["kind"].startswith("required_") for item in preview["coverage_gaps"])
    assert "本章尚无正文" in str(preview["manifest"])


def test_newly_created_blueprint_can_choose_an_intentional_transition(serial):
    from backend.agent_plot_handoff import check_handoff

    _, plots, ctx, _, _ = serial
    bound = flow.bind_handoff(ctx)
    graph = plots.create(
        chapter_id=ctx.context_snapshot["chapter_id"],
        session_id=ctx.session_id,
        operation_id="2",
        content=graph_content(),
    )
    graph["source"]["blueprint"]["continuity"] = {"transition_mode": "flashback"}
    # A new target transition does not alter the referenced upstream version.
    check_handoff(bound, graph=graph)


def test_author_explicit_target_in_unbound_planning_still_reads_the_queue(serial):
    _, _, ctx, draft, _ = serial
    cid = ctx.context_snapshot["chapter_id"]
    snap = dict(ctx.context_snapshot, chapter_id="", _plot_query="编排目标章节 " + cid)
    bound = flow.bind_handoff(replace(ctx, context_snapshot=snap))
    assert not bound.context_snapshot["chapter_id"]
    result = invoke("read_blueprint", bound, {"scope_key": "chapter:" + cid})
    assert result["predecessor_handoff"]["source_kind"] == "candidate"
    assert result["predecessor_handoff"]["excerpt"] == draft["content"]
    other = invoke("read_blueprint", bound, {"scope_key": "chapter:" + draft["chapter_id"]})
    assert draft["content"] not in str(other)


def test_real_continuous_draft_passes_versioned_previous_candidate_to_empty_chapter(tmp_path):
    from core_script import core_script

    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="甲")
    ids = []
    for n in (1, 2):
        path = f"{n}.md"
        (tmp_path / path).write_text("", encoding="utf-8")
        ids.append(story.create_chapter(note_path=path, title=f"第{n}章")["id"])
        blueprint(story, ids[-1])
    plots = PlotService(story, tmp_path)
    calls = []

    def writer(**_):
        script = core_script(output_text="前章候选末尾的蓝帆。" if not calls else "蓝帆向北远去。")
        calls.append(script)
        return script

    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=writer)
    sid = host.create_session("alpha", context={"scope": "author"})["id"]
    PlotBatchService(plots).create(session_id=sid, operation_id="b", chapter_ids=ids, mode="continuous")

    async def run():
        try:
            for i, cid in enumerate(ids):
                graph = plots.create(chapter_id=cid, session_id=sid, operation_id=f"plot-{i}", content=graph_content())
                agreed = confirm(plots, graph, session_id=sid, mode="new", operation_id=f"approve-{i}")
                preview = host.preview_context(
                    "alpha", sid, context={"workflow": "continue_chapter", "query": "新写本章", "chapter_id": cid}
                )
                assert not any(item["kind"].startswith("required_") for item in preview["coverage_gaps"])
                if i:
                    assert "上一章尚无已应用正文" in str(preview["manifest"])
                await flow.dispatch_plot(host, "alpha", agreed)
                for _ in range(400):
                    current = plots.get(graph["id"])
                    if current["status"] not in ("confirmed_pending", "drafting"):
                        break
                    await asyncio.sleep(0.015)
                assert current["status"] == "draft_ready", host._store("alpha").get_submission(
                    sid, "plot-draft-" + agreed["confirmation_id"]
                )
        finally:
            await host.shutdown()

    asyncio.run(run())
    assert len(calls) == 2
    sent = str(calls[1].calls[0])
    assert "前章候选末尾的蓝帆" in sent and "predecessor_handoff" in sent and "不能作为已发生事实" in sent
    assert (tmp_path / "1.md").read_text(encoding="utf-8") == (tmp_path / "2.md").read_text(encoding="utf-8") == ""
