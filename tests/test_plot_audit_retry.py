"""A timed-out plot review can be continued without replaying finished work."""

import asyncio

import pytest

from backend import agent_plot_audit as audit
from backend.http.routers import plot_graphs as api
from backend.story_plot import PlotError, PlotService
from test_agent_plot_audit import high, setup
from test_plot_successor_review import following
from test_story_plot import confirm


def launch(host, plots, graph, monkeypatch):
    calls = []

    async def reviewer(*args, frozen=False):
        assert frozen == (args[4] != graph["audit_id"])
        role = args[-2]
        calls.append(role)
        if args[4] == graph["audit_id"] and role == "logic":
            raise TimeoutError
        return high(len(calls))

    monkeypatch.setattr(audit, "_run_reviewer", reviewer)
    asyncio.run(audit.run_audit(host, plots.pid, graph["audit_id"]))
    return calls


def request(graph, **changes):
    return dict(expected_revision=graph["revision"], session_id=graph["session_id"],
                retry_audit_id=graph["audit_id"], operation_id="retry") | changes


def draft(plots, graph):
    cid = confirm(plots, graph, session_id=graph["session_id"])["confirmation_id"]
    return plots.transition(graph["id"], cid, "draft_ready", turn_id="draft", artifact_id="candidate")


def test_timeout_keeps_advice_without_patches_and_freshness_checks(tmp_path, monkeypatch):
    host, plots, g = setup(tmp_path, complex_route=True)
    following(plots)
    launch(host, plots, g, monkeypatch)
    report = plots.audits.report(g["id"])
    assert report["status"] == "timed_out" and report["completed"] == 1
    assert report["timed_out_roles"] == ["logic"] and "剧情逻辑" in report["message"]
    assert [i["role"] for i in report["issues"]] == ["continuity"]
    assert "patch" not in report["issues"][0]
    (tmp_path / "2.md").write_text("次日清晨。", encoding="utf-8")
    assert plots.audits.report(g["id"])["status"] == "stale"
    assert not plots.audits.report(g["id"])["issues"]
    with pytest.raises(PlotError):
        plots.audits.request(g["id"], **request(g))


@pytest.mark.parametrize("drafted", [False, True])
def test_queued_retry_resumes_only_missing_role_and_does_not_edit(tmp_path, monkeypatch, drafted):
    host, plots, g = setup(tmp_path, complex_route=True)
    following(plots)
    calls = launch(host, plots, g, monkeypatch)
    gid = g["id"]
    if drafted:
        draft(plots, g)
    before = plots.get(gid)
    assert before["audit_status"] == "timed_out"
    assert plots.list_graphs(g["chapter_id"])[0]["audit_status"] == "timed_out"
    assert plots.list_session(g["session_id"])[0]["audit_status"] == "timed_out"
    q = plots.audits
    args = request(g)
    with pytest.raises(PlotError):
        q.request(gid, **request(g, session_id="other"))
    with pytest.raises(PlotError):
        q.request(gid, **request(g, retry_audit_id="foreign"))
    retry = q.request(gid, **args)
    assert retry["status"] == "queued" and retry["id"] != g["audit_id"]
    assert q.request(gid, **args) == retry
    with pytest.raises(PlotError):
        q.request(gid, **request(g, retry_audit_id="bad"))
    with pytest.raises(PlotError):
        q.request(gid, **request(g, operation_id="double-click"))
    assert not q.finish(g["audit_id"], "completed", [])
    # Reload pending work from disk, as startup does. Repeated schedules don't bill twice.
    fresh = PlotService(plots.store, tmp_path)

    async def recover():
        await audit.recover(host, plots.pid)
        await asyncio.gather(*host._plot_audit_tasks.values())
        await audit.run_audit(host, plots.pid, retry["id"])

    asyncio.run(recover())
    assert calls == ["logic", "continuity", "logic"]
    report = fresh.audits.report(gid)
    assert report["status"] == "completed" and report["completed"] == report["total"] == 2
    assert [i["role"] for i in report["issues"]] == ["logic", "continuity"]
    assert report["issues"][1]["suggestion"] == "换人"
    assert q.get(g["audit_id"])["status"] == "timed_out"
    assert q.request(gid, **args) == report
    with pytest.raises(PlotError):
        q.request(gid, **request(g, operation_id="late"))
    after = fresh.get(gid)
    for key in ("revision", "content_hash", "status", "confirmation_id", "turn_id", "artifact_id"):
        assert after[key] == before[key]


def test_interrupted_retry_is_not_silently_replaced(tmp_path, monkeypatch):
    host, plots, g = setup(tmp_path, complex_route=True)
    launch(host, plots, g, monkeypatch)
    q = plots.audits
    retry = q.request(g["id"], **request(g))
    assert q.claim(retry["id"])
    q.recover()
    assert q.report(g["id"])["status"] == "outcome_unknown"
    for original in ("", retry["id"], g["audit_id"]):
        with pytest.raises(PlotError):
            q.request(g["id"], **request(g, operation_id="again", retry_audit_id=original))
    assert not q.finish(retry["id"], "timed_out", [])
    assert not q.pending()


def test_retry_does_not_mix_different_inputs(tmp_path, monkeypatch):
    host, plots, g = setup(tmp_path, complex_route=True)
    calls = launch(host, plots, g, monkeypatch)
    q = plots.audits
    retry = q.request(g["id"], **request(g))
    monkeypatch.setattr(audit, "_evidence", lambda *a: {"chapter_end": "审查范围变化"})
    asyncio.run(audit.run_audit(host, plots.pid, retry["id"]))
    assert calls == ["logic", "continuity"]
    assert q.report(g["id"])["status"] == "stale"
    assert not q.report(g["id"])["issues"]


def test_legacy_timeout_reuses_only_verified_child_via_api(tmp_path, monkeypatch):
    host, plots, g = setup(tmp_path, complex_route=True)
    q = plots.audits
    assert q.claim(g["audit_id"])
    q.advance(g["audit_id"])
    q.finish(g["audit_id"], "timed_out", [], "旧版没有保存分工")
    draft(plots, g)
    monkeypatch.setattr(api, "get_story_agent_service", lambda: host)
    monkeypatch.setattr(api, "_service", lambda _: plots)
    calls = []

    async def legacy(*args):
        assert args[4] == g["audit_id"]
        return high(1) if args[-2] == "continuity" else None

    async def child(*args, frozen=False):
        assert frozen
        calls.append(args[-2])
        return {"status": "completed", "text": '{"issues":[]}'}

    monkeypatch.setattr(audit, "reusable_review", legacy, raising=False)
    monkeypatch.setattr(audit, "_run_reviewer", child)

    async def retry():
        body = api.AuditRequest(**request(g))
        report = await api.request_audit(plots.pid, g["id"], body)
        assert report["status"] == "queued"
        await asyncio.gather(*host._plot_audit_tasks.values())
        return api.audit(plots.pid, g["id"])

    result = asyncio.run(retry())
    assert result["completed"] == 2 and result["status"] == "completed"
    assert calls == ["logic"]
    assert [i["role"] for i in result["issues"]] == ["continuity"]


def test_applied_timeout_uses_original_revision_not_replacement(tmp_path, monkeypatch):
    from backend.agent_plot_flow import dispatch_plot
    from backend.agent_service import AgentService
    from backend.story_documents import ChapterDocumentAdapter
    from backend.story_state import StoryStateStore
    from core_script import core_script
    from test_plot_dispatch import wait_terminal
    from test_story_plot import blueprint, graph_content

    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="甲")
    docs = ChapterDocumentAdapter(tmp_path, story)
    chapter = docs.create(note_path="1.md", title="第一章", content="渡船靠岸。")["id"]
    blueprint(story, chapter)
    script = core_script(output_text="另一个结尾。")
    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    sid = host.create_session("alpha", chapter_id=chapter, context={"scope": "author"}, authorization_mode="auto")["id"]
    async def begin():
        await host.submit_message("alpha", sid, request_id="request", content="讨论渡船")
        return await wait_terminal(host, {"session_id": sid})

    turn = asyncio.run(begin())
    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    plots = PlotService(story, tmp_path, audit_mode="auto")
    content = graph_content()
    content["nodes"][1]["time_anchor"] = "初三"
    g = plots.create(chapter_id=chapter, operation_id="build", session_id=sid, building=True, content=content,
                     origin_turn_id=turn["id"])
    gid = g["id"]
    g = plots.stage(gid, content=content, expected_revision=1, operation_id="stage", complete=True)
    launch(host, plots, g, monkeypatch)
    accepted = confirm(plots, g, session_id=sid, mode="rewrite")

    async def generate():
        await dispatch_plot(host, "alpha", accepted)
        await wait_terminal(host, g)

    asyncio.run(generate())
    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    artifact = plots.get(gid)["artifact_id"]
    assert host.apply_artifact("alpha", sid, artifact, artifact_version=1, request_id="apply")["status"] == "applied"
    applied = docs.get(chapter)
    assert "另一个结尾" in applied["content"]
    assert plots.get(gid)["status"] == "applied"
    assert plots.list_session(sid)[0]["audit_status"] == "timed_out"
    assert plots.list_graphs(chapter)[0]["audit_status"] == "timed_out"
    with pytest.raises(PlotError):
        plots.audits.request(gid, **request(g, retry_audit_id=""))

    recorded = []

    async def child(*args, frozen=False):
        recorded.append((args[-2], frozen))
        assert "渡船靠岸" in args[-1] and "另一个结尾" not in args[-1]
        return high(3)

    monkeypatch.setattr(audit, "_run_reviewer", child)
    report = plots.audits.request(gid, **request(g))
    canceled = plots.audits.cancel(gid, report["id"], g["revision"], sid)
    assert canceled["status"] == "canceled"
    report = plots.audits.request(gid, **request(g, operation_id="again", retry_audit_id=canceled["id"]))
    asyncio.run(audit.run_audit(host, plots.pid, report["id"]))
    assert recorded == [("logic", True)]
    assert plots.audits.report(gid)["status"] == "completed"
    assert plots.get(gid)["status"] == "applied"
    assert docs.get(chapter)["current_revision_id"] == applied["current_revision_id"]
    assert len(script.calls) == 2
    (tmp_path / "1.md").write_text("脱离应用另改。", encoding="utf-8")
    assert plots.audits.report(gid)["status"] == "stale"


def test_repeated_timeouts_keep_an_empty_success_and_ignore_late_deliveries(tmp_path, monkeypatch):
    host, plots, g = setup(tmp_path, complex_route=True)
    calls = []

    async def child(*args, frozen=False):
        assert frozen == (args[4] != g["audit_id"])
        role = args[-2]
        calls.append(role)
        if role == "logic" and calls.count(role) <= 2:
            return {"status": "timed_out"}
        return {"status": "completed", "text": '{"issues":[]}'}

    monkeypatch.setattr(audit, "_run_reviewer", child)
    q = plots.audits
    gid = g["id"]
    for i in range(3):
        report = q.report(gid)
        if i:
            assert report["status"] == "timed_out"
            assert report["completed"] == 1 and not report["issues"]
            prior = report["id"]
            report = q.request(gid, **request(g, operation_id=f"retry-{i}", retry_audit_id=prior))
            assert not q.finish(prior, "completed", [])
        asyncio.run(audit.run_audit(host, plots.pid, report["id"]))
    assert calls == ["logic", "continuity", "logic", "logic"]
    assert q.report(gid)["status"] == "completed"
    assert q.report(gid)["completed"] == 2 and q.report(gid)["issues"] == []
