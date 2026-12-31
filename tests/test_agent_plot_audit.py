"""P7 host. Use temporary project stores and injectable child results."""

import asyncio
import json
from pathlib import Path

import pytest

from backend import agent_plot_audit as audit
from backend.agent_service import AgentService
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from test_story_plot import blueprint, content_of, graph_content


def setup(tmp_path, mode="full", complex_route=False, scope="author"):
    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="甲")
    (tmp_path / "1.md").write_text("船夫已死。", encoding="utf-8")
    chapter = story.create_chapter(note_path="1.md", title="渡口")["id"]
    blueprint(story, chapter)
    host = AgentService(lambda _: story, lambda _: tmp_path)
    sid = host.create_session("alpha", chapter_id=chapter, context={"scope": scope}, authorization_mode=mode)["id"]
    store = host._store("alpha")
    turn = store.create_turn(
        sid,
        request_id="plan",
        prompt="写第一章",
        context={"scope": scope, "chapter_id": chapter, "_plot_phase": "plan"},
    )
    store.update_turn(turn["id"], status="succeeded")
    plots = PlotService(story, tmp_path, audit_mode=mode)
    content = graph_content()
    if complex_route:
        content["nodes"][1]["time_anchor"] = "初三"
    graph = plots.create(
        chapter_id=chapter,
        operation_id="build",
        session_id=sid,
        building=True,
        content=content,
        origin_turn_id=turn["id"],
    )
    graph = plots.stage(graph["id"], content=content, expected_revision=1, operation_id="done", complete=True)
    return host, plots, graph


def high(i):
    return {
        "status": "completed",
        "text": json.dumps(
            {
                "issues": [
                    {
                        "node_id": "n2",
                        "severity": "high",
                        "message": "船夫已死",
                        "suggestion": "换人",
                        "patch": {"action": f"改由第{i}位水手登船"},
                    }
                ]
            }
        ),
    }


def test_full_auto_fixes_bounded_two_rounds_and_preserves_author_gate(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path)
    calls = []

    async def child(*args):
        assert audit.reviewer_allowed(host, "alpha", args[4])
        calls.append(args)
        return high(len(calls))

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", graph["audit_id"]))
    gid = graph["id"]
    result = plots.get(gid)
    assert len(calls) == 3 and len({c[4] for c in calls}) == 3
    assert "船夫已死" in calls[0][-1] and "找妹妹" in calls[0][-1]
    assert result["revision"] == 4 and result["nodes"][1]["action"] == "改由第2位水手登船"
    assert result["status"] == "review" and not result["confirmation_id"]
    assert plots.audits.report(gid)["round"] == 2
    assert (Path(tmp_path) / "1.md").read_text(encoding="utf-8") == "船夫已死。"


@pytest.mark.parametrize("mode", ["auto", "ask", "full"])
def test_manual_auto_and_author_edit_review_only_suggest(tmp_path, monkeypatch, mode):
    host, plots, g = setup(tmp_path, mode, complex_route=True)
    gid = g["id"]
    if mode == "ask":
        assert not g.get("audit_id")
        plots.audits.request(gid, expected_revision=2, session_id=g["session_id"], operation_id="manual")
    if mode == "full":
        content = content_of(g)
        content["nodes"][0]["title"] = "作者内容"
        plots.save(gid, expected_revision=2, operation_id="edit", content=content)
    current = plots.get(gid)
    calls = []

    async def child(*args):
        calls.append(args[-2])
        return high(1)

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", current["audit_id"]))
    assert set(calls) == {"logic", "continuity"}
    report = plots.audits.report(gid)
    assert report["status"] == "completed" and report["completed"] == report["total"] == 2
    assert {issue["role"] for issue in report["issues"]} == set(calls)
    assert plots.get(gid)["revision"] == current["revision"]


@pytest.mark.parametrize(
    "event",
    ["invalid_output", "timed_out", "outcome_unknown", "unavailable", "canceled", "failed", "downgrade", "edit"],
)
def test_interrupted_reviewer_never_modifies_author_version(tmp_path, monkeypatch, event):
    host, plots, graph = setup(tmp_path)
    gid = graph["id"]

    async def child(*args):
        if event == "invalid_output":
            return {"status": "completed", "text": "看起来没问题"}
        if event == "downgrade":
            host.update_authorization_mode("alpha", graph["session_id"], "ask")
            return high(1)
        if event == "edit":
            content = content_of(graph)
            content["nodes"][1]["title"] = "作者改动"
            plots.save(gid, expected_revision=2, operation_id="new", content=content)
            return high(1)
        return {"status": event}

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", graph["audit_id"]))
    assert plots.audits.get(graph["audit_id"])["status"] == {"edit": "stale", "downgrade": "canceled"}.get(event, event)
    assert "action" not in plots.get(gid)["nodes"][1]


@pytest.mark.parametrize("invalid_role", ["logic", "continuity"])
def test_invalid_reviewer_keeps_other_roles_read_only_and_never_auto_repairs(tmp_path, monkeypatch, invalid_role):
    host, plots, graph = setup(tmp_path, complex_route=True)
    gid = graph["id"]

    async def child(*args):
        if args[-2] == invalid_role:
            return {"status": "completed", "text": high(1)["text"].replace("n2", "foreign")}
        return high(2)

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", graph["audit_id"]))
    report = plots.audits.report(gid)
    assert report["status"] == "invalid_output" and (report["completed"], report["total"]) == (1, 2)
    assert {"logic": "剧情逻辑", "continuity": "人物"}[invalid_role] in report["message"]
    assert len(report["issues"]) == 1
    advice = report["issues"][0]
    assert advice["role"] != invalid_role and advice["node_id"] == "n2" and "patch" not in advice
    assert plots.get(gid)["revision"] == graph["revision"]
    assert "action" not in plots.get(gid)["nodes"][1]
    newer = plots.audits.request(gid, expected_revision=2, session_id=graph["session_id"], operation_id="retry")
    assert newer["status"] == "queued" and not newer["issues"]


def test_reader_cannot_send_reviewer_a_chapter(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path, scope="reader")

    async def child(*args):
        pytest.fail("reader submitted confidential evidence to child")

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", graph["audit_id"]))
    assert plots.audits.report(graph["id"])["status"] in ("unavailable", "canceled")


def test_real_planning_automatically_spawns_readonly_review_and_rechecks_edit(tmp_path, monkeypatch):
    from backend.http.routers import plot_graphs as api
    from test_plot_agent_planning import PlotStream
    from core_script import core_script

    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="甲")
    (tmp_path / "1.md").write_text("渡口。", encoding="utf-8")
    chapter = story.create_chapter(note_path="1.md", title="第一章")["id"]
    blueprint(story, chapter)
    plots = PlotService(story, tmp_path)
    plan = PlotStream(chapter, plots, True)
    script = core_script(output_text='{"issues":[]}')

    def factory(**_):
        return script if plan.calls else plan

    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=factory)
    sid = host.create_session("alpha", chapter_id=chapter, context={"scope": "author"}, authorization_mode="full")["id"]
    monkeypatch.setattr(api, "get_story_agent_service", lambda: host)
    monkeypatch.setattr(api, "_service", lambda pid: PlotService(story, tmp_path))

    async def wait_review(gid):
        for _ in range(500):
            r = plots.audits.report(gid)
            if r["status"] not in ("queued", "running"):
                assert r["status"] == "completed", (r, host._store("alpha").list_session_child_runs(sid))
                return
            await asyncio.sleep(0.02)
        pytest.fail("Review did not settle")

    async def run():
        prompt = "续写本章"
        context = {"scope": "author", "workflow": "continue_chapter", "query": prompt}
        preview = host.preview_context("alpha", sid, context=context)
        context.update(context_preparation_id=preview["preparation_id"], context_fingerprint=preview["fingerprint"])
        await host.submit_message("alpha", sid, request_id="plan", content=prompt, context=context)
        for _ in range(500):
            turns = host.timeline("alpha", sid)["turns"]
            if turns and turns[-1]["status"] not in ("queued", "running"):
                break
            await asyncio.sleep(0.02)
        assert turns[-1]["status"] == "succeeded"
        gid = plots.list_session(sid)[0]["id"]
        await wait_review(gid)
        assert len(script.calls) == 1
        content = content_of(plots.get(gid))
        content["nodes"][0]["title"] = "识破船票暗号"
        saved = await api.update_graph(
            "alpha", gid, api.Save(operation_id="edit", expected_revision=3, content=content)
        )
        assert saved["audit_status"] == "queued"
        await wait_review(gid)
        assert len(script.calls) == 2
        assert "识破船票暗号" in str(script.calls[-1].messages)
        host.update_authorization_mode("alpha", sid, "ask")
        report = await api.request_audit(
            "alpha", gid, api.AuditRequest(operation_id="manual", expected_revision=4, session_id=sid)
        )
        assert report["status"] == "queued"
        await wait_review(gid)
        assert len(script.calls) == 3 and len(host.timeline("alpha", sid)["turns"]) == 1
        assert not host.list_artifacts("alpha", sid)["artifacts"]
        assert plots.get(gid)["status"] == "review"
        await host.shutdown()

    asyncio.run(run())


def test_manual_graph_pins_parent_before_the_first_child_and_rechecks_scope(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path, mode="ask")
    sid = graph["session_id"]
    manual = plots.create(chapter_id=graph["chapter_id"], content=graph_content(), operation_id="hand")
    row = plots.audits.request(manual["id"], session_id=sid, expected_revision=1, operation_id="start")
    observed = []

    async def child(*args):
        observed.append(plots.audits.get(row["id"])["parent_turn_id"])
        store = host._store("alpha")
        get = store.get_session
        monkeypatch.setattr(
            store, "get_session", lambda sid: {**get(sid), "context": {"scope": "pov", "viewer_entity_id": "unknown"}}
        )
        assert not audit.reviewer_allowed(host, "alpha", row["id"])
        return high(1)

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", row["id"]))
    assert observed == [graph["origin_turn_id"]]
    assert plots.audits.report(manual["id"])["status"] in ("unavailable", "canceled")


def test_full_mode_stale_outline_prevents_submitting_to_child(tmp_path, monkeypatch):
    host, plots, graph = setup(tmp_path)
    store = host._store("alpha")
    turn = store.get_turn(graph["origin_turn_id"])
    store.update_turn(
        turn["id"],
        context={
            **turn["context"],
            "author_workflow_source": {
                "kind": "outline_draft",
                "id": "old",
                "hash": "x" * 64,
                "chapter_id": graph["chapter_id"],
            },
        },
    )

    async def child(*args):
        pytest.fail("stale outline sent to reviewer")

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(audit.run_audit(host, "alpha", graph["audit_id"]))
    assert plots.audits.report(graph["id"])["status"] in ("stale", "unavailable", "canceled")


def test_three_reviewers_run_once_per_round_on_real_child_ledger(tmp_path):
    """A full-mode recheck must use the new snapshot and the same budgeted parent."""
    from core_script import core_script

    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="甲")
    (tmp_path / "1.md").write_text("船夫已死。", encoding="utf-8")
    chapter = story.create_chapter(note_path="1.md", title="渡口")["id"]
    blueprint(story, chapter)
    scripts = []

    def factory(**_):
        script = core_script(output_text=high(1)["text"] if not scripts else '{"issues":[]}')
        scripts.append(script)
        return script

    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=factory)
    sid = host.create_session("alpha", chapter_id=chapter, context={"scope": "author"}, authorization_mode="full")["id"]
    store = host._store("alpha")
    turn = store.create_turn(
        sid, request_id="plan", prompt="写第一章", context={"scope": "author", "chapter_id": chapter}
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="planner")
    store.finalize_success(
        attempt_id=attempt["id"],
        worker_id="planner",
        lease_token=attempt["lease_token"],
        assistant_text="交审",
        result_history=[],
    )
    plots = PlotService(story, tmp_path, audit_mode="full")
    content = graph_content()
    for n in ("n4", "n5", "n6"):
        content["nodes"].append({"id": n, "title": n})
        content["routes"][0]["node_ids"].append(n)
    gid = plots.create(
        chapter_id=chapter, operation_id="a", session_id=sid, content=content, building=True, origin_turn_id=turn["id"]
    )["id"]
    aid = plots.stage(gid, expected_revision=1, operation_id="b", content=content, complete=True)["audit_id"]

    async def run():
        try:
            await asyncio.gather(audit.run_audit(host, "alpha", aid), audit.run_audit(host, "alpha", aid))
        finally:
            await host.shutdown()

    asyncio.run(asyncio.wait_for(run(), timeout=75))
    report = plots.audits.report(gid)
    assert report["status"] == "completed", report
    assert report["revision"] == 3 and report["round"] == 1 and report["completed"] == report["total"] == 3
    assert len(scripts) == 6
    assert all("改由第1位水手登船" in str(script.calls[0].messages) for script in scripts[3:])
    children = store.list_child_runs(turn["id"])
    assert len(children) == 6 and all(c["budget_used"] == 1 and c["status"] == "succeeded" for c in children)
    assert len(store.list_timeline_turns(sid)) == 1


def test_edit_between_graph_submission_and_parent_settlement_keeps_the_review_queued(tmp_path, monkeypatch):
    host, plots, g = setup(tmp_path)
    parent = g["origin_turn_id"]
    store = host._store("alpha")
    store.update_turn(parent, status="running")
    data = content_of(g)
    data["nodes"][0]["title"] = "作者抢先改好"
    edited = plots.save(g["id"], expected_revision=g["revision"], operation_id="early", content=data)
    calls = []

    async def child(*args):
        calls.append(args[-1])
        return {"status": "completed", "text": '{"issues":[]}'}

    async def run():
        await audit.run_audit(host, "alpha", edited["audit_id"])
        assert plots.audits.report(g["id"])["status"] == "queued"
        assert not calls
        store.update_turn(parent, status="succeeded")
        audit.after_plan(host, "alpha", parent)
        await asyncio.gather(*host._plot_audit_tasks.values())
        assert plots.audits.report(g["id"])["status"] == "completed"

    monkeypatch.setattr(audit, "_run_reviewer", child)
    asyncio.run(run())
    assert len(calls) == 1 and "作者抢先改好" in calls[0]
