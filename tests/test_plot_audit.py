"""Durable graph review requests, author isolation and bounded repair rounds."""

import pytest

from backend.story_backup import counted_table_names
from backend.story_plot import PlotError
from backend.story_state import StoryStateStore
from test_story_plot import content_of, env as env, ready, confirm, start


def test_audit_migration_preserves_v14_graph(env):
    store, _, plots = env
    graph = ready(env)
    with store._connect() as db:
        db.execute("DROP TABLE IF EXISTS story_plot_audits")
        db.execute("UPDATE schema_meta SET value='14' WHERE key='schema_version'")
    for _ in range(2):
        store = StoryStateStore(store.vault_root, project_id="alpha")
        assert store.schema_info()["schema_version"] >= 15
        assert "story_plot_audits" in counted_table_names()
        from backend.story_plot import PlotService

        assert PlotService(store).get(graph["id"])["content_hash"] == graph["content_hash"]


@pytest.mark.parametrize("mode,queued", [("ask", False), ("auto", False), ("full", True)])
def test_audits_are_queued_once_for_the_final_graph_only(env, mode, queued):
    plots = env[-1]
    plots.audit_mode = mode
    graph = start(env)
    assert not graph.get("audit_id")
    gid = graph["id"]
    args = dict(expected_revision=1, operation_id="done", content=content_of(graph), complete=True)
    graph = plots.stage(gid, **args)
    assert bool(graph.get("audit_id")) == queued
    assert plots.stage(gid, **args) == graph
    if queued:
        assert graph["audit_status"] == "queued"
        assert plots.list_session("s")[0]["audit_id"] == graph["audit_id"]
        with pytest.raises(PlotError, match="审查"):
            confirm(plots, graph)
        row = plots.audits.claim(graph["audit_id"])
        assert row["revision"] == 2 and row["trigger"] == "generated"
        assert not plots.audits.claim(graph["audit_id"])
        edited = content_of(graph)
        edited["nodes"][1]["title"] = "改为追船"
        newer = plots.save(gid, expected_revision=2, operation_id="edit", content=edited)
        assert newer["audit_status"] == "queued"
        assert newer["audit_id"] != graph["audit_id"]
        assert plots.audits.get(row["id"])["status"] == "stale"
        assert not plots.audits.finish(row["id"], "completed", [])
        assert plots.get(gid)["nodes"][1]["title"] == "改为追船"


def test_manual_review_is_bound_idempotent_and_cancelable(env):
    graph = ready(env)
    plots = env[-1]
    q = plots.audits
    gid = graph["id"]
    assert q.report(gid)["status"] == "idle"
    args = dict(expected_revision=2, session_id="s", operation_id="manual")
    with pytest.raises(PlotError):
        q.request(gid, **{**args, "session_id": "other"})
    first = q.request(gid, **args)
    assert first["status"] == "queued" and q.request(gid, **args) == first
    with pytest.raises(PlotError):
        q.request(gid, **{**args, "operation_id": "other"})
    assert q.claim(first["id"])["trigger"] == "manual"
    assert q.cancel(gid, first["id"], 2, "s")["status"] == "canceled"
    assert not q.finish(first["id"], "completed", [])
    assert q.request(gid, **args)["status"] == "canceled"
    new = q.request(gid, **{**args, "operation_id": "new"})
    assert new["id"] != first["id"]
    with pytest.raises(PlotError):
        q.cancel(gid, first["id"], 2, "s")
    assert q.claim(new["id"])
    assert q.finish(new["id"], "completed", [{"node_id": "n1"}])
    assert q.report(gid)["issues"] == [{"node_id": "n1"}]
    assert confirm(plots, graph)["status"] == "confirmed_pending"
    assert q.report(gid)["status"] == "stale"


def test_abandoned_inflight_audit_never_replayed(env):
    graph = ready(env)
    q = env[-1].audits
    row = q.request(graph["id"], expected_revision=2, session_id="s", operation_id="audit")
    assert q.claim(row["id"])
    assert q.recover()[0]["id"] == row["id"]
    assert not q.claim(row["id"])
    assert q.report(graph["id"])["status"] == "outcome_unknown"
    assert not q.finish(row["id"], "completed", [])


def test_first_review_superseded_by_quick_edits_preserves_unchecked_scenes(env):
    plots = env[-1]
    plots.audit_mode = "full"
    graph = ready(env)
    for key in ("n1", "n3"):
        content = content_of(graph)
        next(n for n in content["nodes"] if n["id"] == key)["title"] += "改"
        graph = plots.save(graph["id"], operation_id=key, expected_revision=graph["revision"], content=content)
    assert plots.audits.get(graph["audit_id"])["scope"] == ["n1", "n2", "n3"]
    content = content_of(graph)
    content["nodes"][0]["locked"] = True
    locked = plots.save(graph["id"], operation_id="lock", expected_revision=graph["revision"], content=content)
    assert locked["audit_status"] == "queued"


def test_auto_planner_can_request_a_second_opinion_without_writing_authority(tmp_path):
    from test_agent_plot_tools import context, invoke, start
    from backend.story_plot import PlotService

    ctx = context(tmp_path)
    graph = invoke("stage_plot_graph", ctx, start(ctx))
    invoke(
        "request_plot_confirmation",
        ctx,
        {"graph_id": graph["graph_id"], "expected_revision": 1, "review_requested": True},
        "c2",
    )
    plots = PlotService(ctx.store)
    assert plots.audits.report(graph["graph_id"])["status"] == "queued"


def test_restored_audit_does_not_resend_or_transfer_to_another_project(env, tmp_path):
    from backend.story_backup import create_story_backup, restore_story_backup
    from backend.story_plot import PlotService
    from backend.project_backup_service import _import_story_rows

    store, chapter, plots = env
    plots.audit_mode = "full"
    g = ready(env)
    assert g["audit_status"] == "queued"
    archive = create_story_backup(store, tmp_path, tmp_path / "alpha.zip")
    target = tmp_path / "restored"
    restore_story_backup(archive, target, project_id="alpha")
    restored = PlotService(StoryStateStore(target, project_id="alpha"), target)
    assert not restored.audits.pending()
    assert restored.audits.report(g["id"])["status"] == "outcome_unknown"
    other = StoryStateStore(tmp_path, project_id="beta")
    other.create_project(project_id="beta", name="乙")
    _import_story_rows(store.db_path, store.db_path, source_project_id="alpha", target_project_id="beta")
    assert PlotService(other).audits.get(g["audit_id"]) is None
    assert plots.audits.report(g["id"])["status"] == "queued"
